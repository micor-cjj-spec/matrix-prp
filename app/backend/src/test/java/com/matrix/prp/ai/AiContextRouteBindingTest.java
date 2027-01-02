package com.matrix.prp.ai;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.matrix.prp.auth.model.UserProfile;
import java.lang.reflect.Proxy;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.AfterEach;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.server.ResponseStatusException;

class AiContextRouteBindingTest {
    private final List<String> scopes=List.of("tasks");
    private final AtomicInteger reads=new AtomicInteger(), switchAt=new AtomicInteger(Integer.MAX_VALUE);
    private final AtomicInteger calls=new AtomicInteger(), reservations=new AtomicInteger();
    private final AtomicInteger keyReads=new AtomicInteger(), appearAt=new AtomicInteger(Integer.MAX_VALUE);
    private final AtomicReference<String> route=new AtomicReference<>();
    private final Map<String,String> keys=new HashMap<>();
    private final AiKeyCipher cipher=new AiKeyCipher(Base64.getEncoder().encodeToString(new byte[32]));
    private final AiSettingsStore settingsStore=new AiSettingsStore() {
        public Optional<Selection> selection(long u) {
            return Optional.of(reads.incrementAndGet()>=switchAt.get()
                ? new Selection("openai","gpt-4.1-mini") : new Selection("deepseek","deepseek-chat"));
        }
        public Map<String,String> encryptedKeys(long u) {
            if (keyReads.incrementAndGet()==appearAt.get()) personal();
            return Map.copyOf(keys);
        }
        public void putKey(long u,String p,String k) {throw new AssertionError();}
        public void deleteKey(long u,String p) {throw new AssertionError();}
        public void select(long u,String p,String m) {throw new AssertionError();}
    };
    private final AiSettingsService settings=new AiSettingsService(settingsStore,cipher,null,null,
        "synthetic-server","deepseek-chat",10,10,10000,10000);
    private final ObjectMapper json=new ObjectMapper();
    private final AiContextService context=new AiContextService(null,null,null,json,null,null) {
        @Override public Snapshot preview(List<String> s) {
            return new Snapshot(s,LocalDate.now(),Map.of("synthetic","OWNER_PRIVATE_MARKER"));
        }
        @Override public String json(Snapshot s) {return "OWNER_PRIVATE_MARKER";}
        @Override public String augmentPrompt(String s,Snapshot snapshot) {return s+" OWNER_PRIVATE_MARKER";}
    };
    private final AiContextConsentService consent=new AiContextConsentService(context,settings);
    private final AiStore store=(AiStore)Proxy.newProxyInstance(AiStore.class.getClassLoader(),
        new Class[]{AiStore.class},(p,m,a)->switch(m.getName()) {
            case "reserve" -> {reservations.incrementAndGet();yield null;}
            case "completed" -> null;
            case "create" -> new AiStore.Conversation("synthetic-conversation","synthetic",LocalDateTime.now());
            case "append" -> 1L;
            default -> throw new AssertionError(m.getName());
        });
    private final AiModelGateway gateway=new AiModelGateway() {
        public String legacyModel(){return "deepseek-chat";}
        public void requireLegacyConfigured(){}
        public DeepSeekClient.Result stream(Target t,List<DeepSeekClient.ChatMessage> messages,int n,
                java.util.function.Consumer<String> d) {
            assertThat(messages).anyMatch(m->m.content().contains("OWNER_PRIVATE_MARKER"));
            route.set(t.useLegacyDeepSeek()?"SERVER":t.provider().provider().id()+":"+t.provider().model());
            calls.incrementAndGet();
            return new DeepSeekClient.Result("synthetic",1,1);
        }
    };
    private AiService service() {
        return service(false, Runnable::run, null, null);
    }
    private AiService service(boolean useTools, org.springframework.core.task.TaskExecutor executor,
            AiToolPlanner planner, AiToolRegistry registry) {
        var env=new StandardEnvironment();
        if (!useTools) env.setActiveProfiles("test");
        SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
            new UserProfile(7,"synthetic","Synthetic"),null,List.of()));
        return new AiService(store,gateway,settings,consent,planner,registry,null,json,env,executor,
            100,10,10,10000,10000);
    }
    private void personal(){keys.put("deepseek",cipher.encrypt(7,"deepseek","synthetic-a"));}
    private String token(){return consent.confirm(consent.preview(scopes).previewId()).contextToken();}
    @AfterEach void clean(){consent.stopGrantCleanup();SecurityContextHolder.clearContext();}
    @Test void removalCannotSwitchToServerOrChargeQuota() {
        var svc=service();personal();String token=token();keys.clear();
        assertThatThrownBy(()->svc.chat(null,"synthetic",scopes,token))
            .isInstanceOfSatisfying(ResponseStatusException.class,e->assertThat(e.getStatusCode().value()).isEqualTo(409));
        assertThatThrownBy(()->svc.chat(null,"synthetic",scopes,token)).isInstanceOf(ResponseStatusException.class);
        assertThat(calls.get()).isZero();assertThat(reservations.get()).isZero();
    }
    @Test void appearanceCannotSwitchToPersonal() {
        var svc=service();String token=token();personal();
        assertThatThrownBy(()->svc.chat(null,"synthetic",scopes,token))
            .isInstanceOfSatisfying(ResponseStatusException.class,e->assertThat(e.getStatusCode().value()).isEqualTo(409));
        assertThat(calls.get()).isZero();assertThat(reservations.get()).isZero();
    }
    @Test void selectionRaceCannotRedirectReviewedSnapshot() {
        var svc=service();personal();keys.put("openai",cipher.encrypt(7,"openai","synthetic-b"));
        String token=token();switchAt.set(reads.get()+2);
        svc.chat(null,"synthetic",scopes,token);
        assertThat(calls.get()).isEqualTo(1);assertThat(route.get()).isEqualTo("deepseek:deepseek-chat");
        assertThat(reservations.get()).isEqualTo(1);
    }
    @Test void sourceChangeBeforeConfirmRequiresAnotherReview() {
        service(); String preview=consent.preview(scopes).previewId(); personal();
        assertThatThrownBy(()->consent.confirm(preview))
            .isInstanceOfSatisfying(ResponseStatusException.class,e->assertThat(e.getStatusCode().value()).isEqualTo(409));
        assertThat(calls.get()).isZero();assertThat(reservations.get()).isZero();
    }
    @Test void serverSourceRaceAtResolutionRejectsBeforeAdmission() {
        var svc=service();String token=token();
        appearAt.set(keyReads.get()+2);
        assertThatThrownBy(()->svc.chat(null,"synthetic",scopes,token))
            .isInstanceOfSatisfying(ResponseStatusException.class,e->assertThat(e.getStatusCode().value()).isEqualTo(409));
        assertThatThrownBy(()->svc.chat(null,"synthetic",scopes,token)).isInstanceOf(ResponseStatusException.class);
        assertThat(calls.get()).isZero();assertThat(reservations.get()).isZero();
    }
    @Test void delayedWorkerUsesSameReviewedServerRuntimeForPlanner() throws Exception {
        AtomicReference<Runnable> queued=new AtomicReference<>();
        AtomicReference<AiSettingsService.Runtime> planned=new AtomicReference<>();
        AiToolPlanner planner=mock(AiToolPlanner.class);
        AiToolRegistry registry=mock(AiToolRegistry.class);
        when(registry.definitions(anySet())).thenReturn(List.of());
        when(planner.plan(any(),anyList(),anyList())).thenAnswer(inv->{
            planned.set(inv.getArgument(0));return List.of();
        });
        var svc=service(true, queued::set, planner, registry);
        svc.chat(null,"synthetic",scopes,token());
        assertThat(queued.get()).isNotNull();assertThat(reservations.get()).isZero();
        int readCount=keyReads.get(), selectionCount=reads.get();
        personal();switchAt.set(selectionCount+1);
        queued.get().run();
        assertThat(keyReads.get()).isEqualTo(readCount);
        assertThat(reads.get()).isEqualTo(selectionCount);
        assertThat(planned.get()).isNotNull();
        assertThat(planned.get().legacy()).isTrue();
        assertThat(planned.get().apiKey()).isEqualTo("synthetic-server");
        assertThat(planned.get().provider().id()).isEqualTo("deepseek");
        assertThat(planned.get().model()).isEqualTo("deepseek-chat");
        assertThat(calls.get()).isEqualTo(1);assertThat(route.get()).isEqualTo("SERVER");
        assertThat(reservations.get()).isEqualTo(1);
    }
    @Test void unchangedServerRouteRemainsCompatible() {
        var svc=service();svc.chat(null,"synthetic",scopes,token());
        assertThat(calls.get()).isEqualTo(1);assertThat(route.get()).isEqualTo("SERVER");
    }
}
