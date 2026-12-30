package com.matrix.prp.ops;

import com.fasterxml.jackson.databind.JsonNode;
import com.matrix.prp.auth.service.AuthService;
import com.matrix.prp.common.api.ApiResponse;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import java.io.IOException;
import java.util.List;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/admin/staging-ops")
@Profile("staging & !prod & !production")
@ConditionalOnProperty(name="prp.staging-ops.enabled", havingValue="true")
@Tag(name="预发布只读运维")
public class StagingOpsController {
    private final AuthService auth;
    private final StagingOps ops;

    public StagingOpsController(AuthService auth, StagingOps ops) {
        this.auth = auth;
        this.ops = ops;
    }

    @GetMapping
    @Operation(summary="本人提交的预发布任务及采样结果")
    public ResponseEntity<ApiResponse<List<StagingOps.Task>>> list() {
        long owner = auth.requireAdmin().id();
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.success(ops.list(owner)));
    }

    @PostMapping(consumes=MediaType.APPLICATION_JSON_VALUE)
    @Operation(summary="提交固定范围的预发布只读采样")
    public ResponseEntity<ApiResponse<StagingOps.Task>> create(@RequestBody JsonNode input) {
        long owner = auth.requireAdmin().id();
        if (!input.isObject() || input.size()!=2 || !input.path("kind").isTextual() || !input.path("minutes").isInt())
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        try {
            var kind = StagingOps.Kind.valueOf(input.get("kind").textValue());
            var task = ops.submit(owner,kind,input.get("minutes").intValue());
            return ResponseEntity.accepted().cacheControl(CacheControl.noStore()).body(ApiResponse.success(task));
        } catch (IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        } catch (IOException e) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        }
    }
}
