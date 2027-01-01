package com.matrix.prp.ops;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.nio.file.*;
import java.nio.file.attribute.PosixFileAttributeView;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Clock;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/** Single staging instance. Only the request directory is shared writable by PRP. */
@Service
@Profile("staging & !prod & !production")
@ConditionalOnProperty(name="prp.staging-ops.enabled", havingValue="true")
public class StagingOps {
    public enum Kind { ALL, RESOURCES, CONTAINERS, HEALTH, LOGS }
    public enum Status { QUEUED, RUNNING, SUCCEEDED, PARTIAL, FAILED, TIMEOUT, INVALID }
    public record Task(String id, long owner, Kind kind, int minutes, long created,
                       long changed, Status status, Map<String,Long> metrics) {
        boolean active() { return status == Status.QUEUED || status == Status.RUNNING; }
        Task update(Status next, long time, Map<String,Long> values) {
            return new Task(id, owner, kind, minutes, created, time, next, Map.copyOf(values));
        }
    }
    private static final ObjectMapper JSON = new ObjectMapper()
        .enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION)
        .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private static final Map<String,Long> HOST = Map.of("cpuPct",100L,"cores",65536L,
        "memMiB",1L<<40,"availableMiB",1L<<40,"diskMiB",1L<<44,"freeMiB",1L<<44,"load100",100_000_000L);
    private static final Map<String,Long> SERVICE = Map.of("http",599L,"latencyMs",30000L,"up",1L);
    private static final Map<String,Long> CONTAINERS = Map.of("State",6L,"Restarts",2147483647L,"Health",3L);
    private static final Map<String,Long> LOGS = Map.of("Lines",500L,"Limited",1L,"Errors",500L,
        "Warnings",500L,"Timeouts",500L,"ServerErrors",500L);
    private final Path request, result, journal;
    private final Clock clock;
    private List<Task> tasks;

    @org.springframework.beans.factory.annotation.Autowired
    public StagingOps(@Value("${prp.staging-ops.root:/var/lib/prp-staging-ops}") String base) throws IOException {
        this(Path.of(base),Clock.systemUTC());
    }

    StagingOps(Path root, Clock clock) throws IOException {
        this.clock = clock;
        request = root.resolve("in/request.json");
        result = root.resolve("out/result.json");
        journal = root.resolve("state/history.json");
        for (Path file : List.of(request,result,journal)) {
            if (!Files.isDirectory(file.getParent(), LinkOption.NOFOLLOW_LINKS)) throw new IOException("Missing ops directory");
        }
        tasks = Files.exists(journal, LinkOption.NOFOLLOW_LINKS)
            ? List.of(JSON.readValue(read(journal, 512000),Task[].class)) : List.of();
    }

    private static byte[] read(Path file, int limit) throws IOException {
        if (!Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid file");
        try (var stream = Files.newInputStream(file,LinkOption.NOFOLLOW_LINKS)) {
            byte[] data = stream.readNBytes(limit+1);
            if (data.length>limit) throw new IOException("Size limit");
            return data;
        }
    }

    private static void write(Path file,Object value) throws IOException {
        write(file,value,false);
    }

    /** Temp files start as 0600. Only the request is opened to its directory's group, for the separate consumer identity. */
    private static void write(Path file,Object value,boolean groupReadable) throws IOException {
        Path temp = Files.createTempFile(file.getParent(),"ops-",".tmp");
        try {
            Files.write(temp,JSON.writeValueAsBytes(value));
            if (groupReadable && Files.getFileAttributeView(temp,PosixFileAttributeView.class)!=null)
                Files.setPosixFilePermissions(temp,PosixFilePermissions.fromString("rw-r-----"));
            Files.move(temp,file,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temp);
        }
    }

    private void save(Task task) throws IOException {
        var next = new ArrayList<Task>();
        next.add(task);
        tasks.stream().filter(t -> !t.id().equals(task.id())).limit(99).forEach(next::add);
        write(journal,next);
        tasks = List.copyOf(next);
    }

    public synchronized List<Task> list(long owner) {
        return tasks.stream().filter(t -> t.owner()==owner).toList();
    }

    public synchronized Task submit(long owner, Kind kind, int minutes) throws IOException {
        if (kind==null || !Set.of(5,15,60).contains(minutes))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        long now = clock.millis();
        if (!tasks.isEmpty()) {
            var prior = tasks.getFirst();
            if (prior.active()) throw new ResponseStatusException(HttpStatus.CONFLICT);
            if (now-prior.created()<10000) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        }
        var task = new Task(UUID.randomUUID().toString().replace("-",""),owner,kind,minutes,
            now,now,Status.QUEUED,Map.of());
        save(task);
        try {
            write(request,Map.of("id",task.id(),"kind",kind,"minutes",minutes,"created",now),true);
        } catch (IOException error) {
            save(task.update(Status.FAILED,now,Map.of()));
            throw error;
        }
        return task;
    }

    @Scheduled(fixedDelay=1500)
    public synchronized void refresh() throws IOException {
        if (tasks.isEmpty() || !tasks.getFirst().active()) return;
        Task t = tasks.getFirst();
        long now = clock.millis();
        if (now-t.created()>90000 || now<t.created()) {
            save(t.update(Status.TIMEOUT,now,Map.of()));
            return;
        }
        if (!Files.exists(result,LinkOption.NOFOLLOW_LINKS)) return;
        Task next;
        try {
            JsonNode doc = JSON.readTree(read(result,4096));
            if (!t.id().equals(doc.path("id").textValue())) return;
            require(doc.size()==7 && t.kind().name().equals(doc.path("kind").textValue()));
            require(number(doc,"minutes",60)==t.minutes() && number(doc,"created",Long.MAX_VALUE)==t.created());
            long time = number(doc,"sampled",Long.MAX_VALUE);
            require(time>=t.changed() && time<=now+2000);
            Status state = Status.valueOf(doc.path("status").asText(""));
            require(Set.of(Status.RUNNING,Status.FAILED,Status.PARTIAL,Status.SUCCEEDED).contains(state));
            var metrics = validate(t.kind(),state,doc.path("metrics"));
            next = t.update(state,time,metrics);
        } catch (IOException | IllegalArgumentException e) {
            next = t.update(Status.INVALID,now,Map.of());
        }
        if (!next.equals(t)) save(next);
    }

    private static void require(boolean ok) {
        if (!ok) throw new IllegalArgumentException("Invalid sample");
    }
    private static long number(JsonNode doc, String name, long max) {
        JsonNode n = doc.path(name);
        require(n.isIntegralNumber() && n.canConvertToLong() && n.longValue()>=0 && n.longValue()<=max);
        return n.longValue();
    }

    static Map<String,Long> validate(Kind kind,Status status,JsonNode metrics) {
        require(metrics instanceof ObjectNode);
        var values = new TreeMap<String,Long>();
        var groups = new ArrayList<Map<String,Long>>();
        if (kind==Kind.ALL || kind==Kind.RESOURCES) groups.add(HOST);
        if (kind==Kind.ALL || kind==Kind.HEALTH) groups.add(SERVICE);
        for (String role : List.of("backend","gateway")) {
            for (Kind section : List.of(Kind.CONTAINERS,Kind.LOGS)) {
                if (kind!=Kind.ALL && kind!=section) continue;
                var group = new HashMap<String,Long>();
                (section==Kind.LOGS ? LOGS : CONTAINERS).forEach((k,v)->group.put(role+k,v));
                groups.add(group);
            }
        }
        int count=0;
        for (var group:groups) {
            if (group.keySet().stream().noneMatch(metrics::has)) continue;
            group.forEach((key,max)->values.put(key,number(metrics,key,max)));
            count++;
        }
        require(values.size()==metrics.size());
        require(switch (status) {
            case SUCCEEDED -> count==groups.size();
            case PARTIAL -> count>0 && count<groups.size();
            default -> count==0;
        });
        if (values.containsKey("cores")) require(values.get("cores")>0 && values.get("memMiB")>0 &&
            values.get("diskMiB")>0 && values.get("availableMiB")<=values.get("memMiB") &&
            values.get("freeMiB")<=values.get("diskMiB"));
        if (values.containsKey("up")) require(values.get("http")>=100 &&
            (values.get("up")==0 || values.get("http")==200));
        for (String role : List.of("backend","gateway")) {
            if (values.containsKey(role+"Lines")) {
                for (String field:List.of("Errors","Warnings","Timeouts","ServerErrors"))
                    require(values.get(role+field)<=values.get(role+"Lines"));
            }
        }
        return values;
    }
}
