package com.matrix.prp.ops;

import static org.junit.jupiter.api.Assertions.*;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.matrix.prp.auth.model.UserProfile;
import com.matrix.prp.auth.service.AuthService;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Clock;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

class StagingOpsTest {
    @TempDir Path root;
    private StagingOps ops;
    private final Clock clock = mock(Clock.class);
    private final ObjectMapper json = new ObjectMapper();
    private final long start = 1800000000000L;

    @BeforeEach void init() throws Exception {
        for (String name : new String[]{"in","out","state"}) Files.createDirectory(root.resolve(name));
        when(clock.millis()).thenReturn(start);
        ops = new StagingOps(root,clock);
    }

    private ObjectNode sample(String status) throws Exception {
        var msg = (ObjectNode) json.readTree(root.resolve("in/request.json").toFile());
        msg.put("status",status).put("sampled",clock.millis()).putObject("metrics");
        return msg;
    }
    private void deliver(ObjectNode doc) throws Exception {
        json.writeValue(root.resolve("out/result.json").toFile(),doc);
        ops.refresh();
    }
    @Test void lifecycleAndIsolation() throws Exception {
        var task=ops.submit(7,StagingOps.Kind.HEALTH,15);
        assertEquals(StagingOps.Status.QUEUED,task.status());
        assertTrue(ops.list(9).isEmpty());
        assertEquals(HttpStatus.CONFLICT, assertThrows(ResponseStatusException.class,
            ()->ops.submit(9,StagingOps.Kind.LOGS,15)).getStatusCode());
        deliver(sample("RUNNING").put("id","stale"));
        assertEquals(task,ops.list(7).getFirst());
        deliver(sample("RUNNING"));
        assertEquals(StagingOps.Status.RUNNING,ops.list(7).getFirst().status());
        var done=sample("SUCCEEDED");
        done.putObject("metrics").put("http",503).put("up",0).put("latencyMs",82);
        deliver(done);
        var saved=new StagingOps(root,clock).list(7).getFirst();
        assertEquals(StagingOps.Status.SUCCEEDED,saved.status());
        assertEquals(0L,saved.metrics().get("up"));
        assertEquals(HttpStatus.TOO_MANY_REQUESTS,assertThrows(ResponseStatusException.class,
            ()->ops.submit(7,StagingOps.Kind.ALL,15)).getStatusCode());
    }

    @Test void onlyTheRequestIsGroupReadable() throws Exception {
        assumeTrue(Files.getFileStore(root).supportsFileAttributeView("posix"));
        ops.submit(7,StagingOps.Kind.HEALTH,15);
        assertEquals("rw-r-----",PosixFilePermissions.toString(
            Files.getPosixFilePermissions(root.resolve("in/request.json"))));
        assertEquals("rw-------",PosixFilePermissions.toString(
            Files.getPosixFilePermissions(root.resolve("state/history.json"))));
    }

    @Test void invalidEvidenceIsNotStored() throws Exception {
        ops.submit(7,StagingOps.Kind.HEALTH,5);
        var doc=sample("SUCCEEDED");
        doc.putObject("metrics").put("http",200).put("up",1).put("latencyMs",1).put("message","never-store");
        deliver(doc);
        assertEquals(StagingOps.Status.INVALID,ops.list(7).getFirst().status());
        assertFalse(Files.readString(root.resolve("state/history.json")).contains("never-store"));
    }

    @Test void expiryAndPartial() throws Exception {
        ops.submit(7,StagingOps.Kind.ALL,5);
        when(clock.millis()).thenReturn(start+91000);
        ops.refresh();
        assertEquals(StagingOps.Status.TIMEOUT,ops.list(7).getFirst().status());
        ops.submit(7,StagingOps.Kind.ALL,60);
        var doc=sample("PARTIAL");
        doc.putObject("metrics").put("http",200).put("up",1).put("latencyMs",4);
        deliver(doc);
        assertEquals(StagingOps.Status.PARTIAL,ops.list(7).getFirst().status());
        assertEquals(2,ops.list(7).size());
    }

    @Test void boundsAndKind() {
        var doc=json.createObjectNode().put("http",503).put("up",1).put("latencyMs",3);
        assertThrows(IllegalArgumentException.class,()->StagingOps.validate(StagingOps.Kind.HEALTH,StagingOps.Status.SUCCEEDED,doc));
        doc.put("http",200);
        assertThrows(IllegalArgumentException.class,()->StagingOps.validate(StagingOps.Kind.LOGS,StagingOps.Status.SUCCEEDED,doc));
        assertThrows(IllegalArgumentException.class,()->StagingOps.validate(StagingOps.Kind.ALL,StagingOps.Status.SUCCEEDED,doc));
        doc.put("up","1");
        assertThrows(IllegalArgumentException.class,()->StagingOps.validate(StagingOps.Kind.HEALTH,StagingOps.Status.SUCCEEDED,doc));
    }

    @Test void apiRequiresAdminAndRejectsFreeText() throws Exception {
        AuthService auth=mock(AuthService.class);
        var api=new StagingOpsController(auth,ops);
        var input=json.createObjectNode().put("kind","ALL").put("minutes",15);
        when(auth.requireAdmin()).thenThrow(new ResponseStatusException(HttpStatus.FORBIDDEN));
        assertThrows(ResponseStatusException.class,api::list);
        assertThrows(ResponseStatusException.class,()->api.create(input));
        reset(auth);
        when(auth.requireAdmin()).thenReturn(new UserProfile(42,"admin","Admin",true));
        for(var bad: new ObjectNode[]{input.deepCopy().put("target","other"),input.deepCopy().put("minutes",7),
                input.deepCopy().put("kind","SHELL"),input.deepCopy().put("minutes","5")})
            assertEquals(HttpStatus.BAD_REQUEST,assertThrows(ResponseStatusException.class,()->api.create(bad)).getStatusCode());
        assertFalse(Files.exists(root.resolve("in/request.json")));
        assertEquals(HttpStatus.ACCEPTED,api.create(input).getStatusCode());
        assertEquals("no-store",api.list().getHeaders().getCacheControl());
        assertEquals(42,ops.list(42).getFirst().owner());
    }

    @Test void dispatchThroughHttpThenCollectAndReload() throws Exception {
        AuthService auth=mock(AuthService.class);
        when(auth.requireAdmin()).thenReturn(new UserProfile(17,"owner","Owner",true));
        var web=org.springframework.test.web.servlet.setup.MockMvcBuilders
            .standaloneSetup(new StagingOpsController(auth,ops)).build();
        String path="/api/admin/staging-ops";
        var dispatch=web.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post(path)
            .contentType("application/json").content("{\"kind\":\"ALL\",\"minutes\":15}"))
            .andReturn().getResponse();
        assertEquals(202,dispatch.getStatus());
        var submitted=json.readTree(dispatch.getContentAsByteArray()).get("data");
        assertEquals("QUEUED",submitted.get("status").asText());
        var doc=sample("SUCCEEDED");
        assertEquals(submitted.get("id"),doc.get("id"));
        var metrics=doc.putObject("metrics");
        metrics.put("cpuPct",30).put("cores",2).put("load100",80).put("memMiB",2048)
            .put("availableMiB",500).put("diskMiB",50000).put("freeMiB",2000)
            .put("up",1).put("latencyMs",10).put("http",200);
        for(String role: new String[]{"gateway","backend"}) {
            metrics.put(role+"State",1).put(role+"Restarts",2).put(role+"Health",0);
            for(String field:new String[]{"Lines","Limited","Errors","Warnings","Timeouts","ServerErrors"})
                metrics.put(role+field,0);
        }
        deliver(doc);
        var response=web.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get(path))
            .andReturn().getResponse();
        assertEquals(200,response.getStatus());
        var saved=json.readTree(response.getContentAsByteArray()).get("data").get(0);
        assertEquals("SUCCEEDED",saved.get("status").textValue());
        assertEquals(metrics,saved.get("metrics"));
        assertEquals(28,new StagingOps(root,clock).list(17).getFirst().metrics().size());
    }

    @Test void productionAndDisabledProfilesAreClosed() {
        var runner=new ApplicationContextRunner().withUserConfiguration(StagingOps.class,StagingOpsController.class)
            .withBean(AuthService.class,()->mock(AuthService.class))
            .withPropertyValues("prp.staging-ops.root="+root);
        runner.withPropertyValues("spring.profiles.active=staging").run(c->assertTrue(c.getBeansOfType(StagingOps.class).isEmpty()));
        for (String profile:new String[]{"prod","staging,production","staging,prod","default"})
            runner.withPropertyValues("prp.staging-ops.enabled=true","spring.profiles.active="+profile)
                .run(c->assertTrue(c.getBeansOfType(StagingOpsController.class).isEmpty()));
        runner.withPropertyValues("prp.staging-ops.enabled=true","spring.profiles.active=staging")
            .run(c->assertEquals(1,c.getBeansOfType(StagingOpsController.class).size()));
    }
}
