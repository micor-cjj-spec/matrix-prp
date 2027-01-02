package com.matrix.prp.ai;

import com.matrix.prp.auth.security.CurrentUser;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/**
 * Single-node, short-lived one-shot data sharing permits.
 * A preview is NOT consent; only an explicit confirm action issues a send token.
 * Neither preview data nor confirmation tokens are persisted in chat history.
 */
@Service
public class AiContextConsentService {
    private static final long TTL_MILLIS = 3 * 60_000L;
    private static final int MAX_PENDING = 2048;
    private static final int MAX_PENDING_PER_OWNER = 64;
    public record Prepared(String previewId, List<String> scopes, LocalDate date, Map<String,Object> data,
                           String provider, String model, boolean personalKey) {}
    public record Confirmed(String contextToken, List<String> scopes) {}
    public record AuthorizedContext(AiContextService.Snapshot snapshot, String provider,
                                    String model, boolean personalKey) {}
    private record Grant(long userId, AiContextService.Snapshot snapshot,
                         String provider, String model, boolean personalKey, long expiresAt) {}

    private final AiContextService context;
    private final AiSettingsService settings;
    private final PersonalOsGrantRegistry<Grant> grants = new PersonalOsGrantRegistry<>(
        MAX_PENDING, MAX_PENDING_PER_OWNER, Grant::userId, Grant::expiresAt, System::currentTimeMillis);

    public AiContextConsentService(AiContextService context, AiSettingsService settings) {
        this.context = context; this.settings = settings;
    }

    public Prepared preview(List<String> scopes) {
        long user = CurrentUser.id();
        AiContextService.Snapshot snapshot = context.preview(scopes);
        context.json(snapshot); // fail closed on oversized context
        AiSettingsStore.Selection chosen = settings.selection(user);
        String id = UUID.randomUUID().toString();
        boolean personalKey = settings.hasPersonalKey(user, chosen.provider());
        if (!grants.putPreview(id, new Grant(user, snapshot, chosen.provider(), chosen.model(),
            personalKey, expiry())))
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "Too many pending context approvals");
        return new Prepared(id, snapshot.scopes(), snapshot.date(), snapshot.data(),
            chosen.provider(), chosen.model(), personalKey);
    }

    public Confirmed confirm(String previewId) {
        long user = CurrentUser.id();
        Grant draft = grants.peek(previewId, false);
        requireGrant(draft, user);
        if (settings.hasPersonalKey(user, draft.provider()) != draft.personalKey()) throw credentialChanged();
        String token = UUID.randomUUID().toString();
        if (!grants.approve(previewId, token, draft)) throw invalid();
        return new Confirmed(token, draft.snapshot().scopes());
    }

    public AuthorizedContext consume(String token, List<String> expectedScopes) {
        long user = CurrentUser.id();
        Grant grant = grants.peek(token, true);
        requireGrant(grant, user);
        if (!grant.snapshot().scopes().equals(expectedScopes))
            throw invalid();
        if (!grants.consume(token, grant))
            throw invalid();
        if (settings.hasPersonalKey(user, grant.provider()) != grant.personalKey()) throw credentialChanged();
        return new AuthorizedContext(grant.snapshot(), grant.provider(), grant.model(), grant.personalKey());
    }

    private void requireGrant(Grant grant, long user) {
        if (grant == null || grant.userId() != user || System.currentTimeMillis() >= grant.expiresAt())
            throw invalid();
        AiSettingsStore.Selection chosen = settings.selection(user);
        if (!grant.provider().equals(chosen.provider()) || !grant.model().equals(chosen.model()))
            throw invalid();
    }
    public String augment(String userText, AiContextService.Snapshot snapshot) {
        return context.augmentPrompt(userText, snapshot);
    }

    private static long expiry() { return System.currentTimeMillis() + TTL_MILLIS; }
    static ResponseStatusException credentialChanged() {
        return new ResponseStatusException(HttpStatus.CONFLICT,
            "AI credential source changed; review again before external sharing");
    }
    private static ResponseStatusException invalid() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "Context approval missing, expired, or already used");
    }
    @PostConstruct void startGrantCleanup() { grants.startCleanup(15_000); }
    @PreDestroy void stopGrantCleanup() { grants.close(); }
}
