package com.matrix.prp.ai;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.matrix.prp.auth.model.UserProfile;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.server.ResponseStatusException;

class AiContextConsentCapacityTest {
    private final AiContextService context=mock(AiContextService.class);
    private final AiSettingsService settings=mock(AiSettingsService.class);
    private final AiContextConsentService service=new AiContextConsentService(context,settings);
    private final List<String> scopes=List.of("tasks");
    private final AiContextService.Snapshot snapshot=
        new AiContextService.Snapshot(scopes,LocalDate.of(2026,12,13),Map.of("tasks",Map.of("openCount",1)));

    private void as(long owner) {
        SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
            new UserProfile(owner,"synthetic","Synthetic"),null,List.of()));
    }

    @AfterEach void clean() { service.stopGrantCleanup(); SecurityContextHolder.clearContext(); }

    @Test void capacityAndConfirmationAreAtomicAndWrongOwnerCannotConsume() throws Exception {
        as(7);
        when(context.preview(scopes)).thenReturn(snapshot);
        when(settings.selection(7)).thenReturn(new AiSettingsStore.Selection("deepseek","deepseek-chat"));
        var first=service.preview(scopes);
        for(int i=1;i<63;i++) service.preview(scopes);
        var ready=new CountDownLatch(2);
        var start=new CountDownLatch(1);
        var pool=Executors.newFixedThreadPool(2);
        try {
            Callable<Boolean> attempt=()->{
                as(7);
                try {
                    ready.countDown();
                    if(!start.await(5,TimeUnit.SECONDS)) throw new IllegalStateException("start timeout");
                    service.preview(scopes);
                    return true;
                } catch(ResponseStatusException ex) {
                    if(ex.getStatusCode().equals(HttpStatus.TOO_MANY_REQUESTS)) return false;
                    throw ex;
                } finally { SecurityContextHolder.clearContext(); }
            };
            var a=pool.submit(attempt);
            var b=pool.submit(attempt);
            assertThat(ready.await(5,TimeUnit.SECONDS)).isTrue();
            start.countDown();
            assertThat(List.of(a.get(10,TimeUnit.SECONDS),b.get(10,TimeUnit.SECONDS)))
                .containsExactlyInAnyOrder(true,false);
        } finally {start.countDown();pool.shutdownNow();}
        var token=service.confirm(first.previewId()).contextToken();
        assertThatThrownBy(()->service.preview(scopes))
            .isInstanceOfSatisfying(ResponseStatusException.class,ex->
                assertThat(ex.getStatusCode()).isEqualTo(HttpStatus.TOO_MANY_REQUESTS));
        as(8);
        when(settings.selection(8)).thenReturn(new AiSettingsStore.Selection("deepseek","deepseek-chat"));
        assertThat(service.preview(scopes)).isNotNull();
        assertThatThrownBy(()->service.consume(token,scopes)).isInstanceOf(ResponseStatusException.class);
        as(7);
        assertThatThrownBy(()->service.consume(token,List.of("finance"))).isInstanceOf(ResponseStatusException.class);
        assertThat(service.consume(token,scopes).snapshot()).isEqualTo(snapshot);
        assertThatThrownBy(()->service.consume(token,scopes)).isInstanceOf(ResponseStatusException.class);
        assertThat(service.preview(scopes)).isNotNull();
    }
}
