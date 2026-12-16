package com.matrix.prp.wellness;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.matrix.prp.ai.AiProviderCatalog;
import com.matrix.prp.ai.AiSettingsService;
import com.matrix.prp.ai.AiStore;
import com.matrix.prp.ai.SpringAiStructuredModelClient;
import com.matrix.prp.ai.SpringAiVisionModelClient;
import com.matrix.prp.auth.model.UserProfile;
import com.matrix.prp.wellness.WellnessModels.Profile;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.server.ResponseStatusException;
import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class WellnessVisionPrivacyTests {
    private static final String SENTINEL="SYNTHETIC_PRIVATE_MARKER";
    private final ObjectMapper json=new ObjectMapper();
    private final JdbcTemplate db=mock(JdbcTemplate.class);
    private final WellnessService wellness=mock(WellnessService.class);
    private final AiSettingsService settings=mock(AiSettingsService.class);
    private final AiStore usage=mock(AiStore.class);
    private final SpringAiStructuredModelClient text=mock(SpringAiStructuredModelClient.class);
    private final SpringAiVisionModelClient vision=mock(SpringAiVisionModelClient.class);
    private final String day=LocalDate.now(ZoneId.of("Asia/Shanghai")).toString();

    private void owner(long id) {
        SecurityContextHolder.getContext().setAuthentication(
            new UsernamePasswordAuthenticationToken(new UserProfile(id,"synthetic","Synthetic"),null,List.of()));
    }
    @BeforeEach void setup() {
        owner(17);
        when(wellness.profile()).thenReturn(new Profile(null,"Asia/Shanghai"));
        when(settings.resolve(17L)).thenReturn(new AiSettingsService.Runtime(
            AiProviderCatalog.require("openai"),"gpt-4.1-mini","synthetic-key",false));
    }
    @AfterEach void cleanup(){ SecurityContextHolder.clearContext(); }
    private WellnessAiDraftService service(){
        return new WellnessAiDraftService(db,wellness,settings,usage,json,text,true,
            vision,true,200,1000,250000,1000000);
    }
    private MockMultipartFile photo() throws Exception {
        var out=new ByteArrayOutputStream();
        assertThat(ImageIO.write(new BufferedImage(32,32,BufferedImage.TYPE_INT_RGB),"jpeg",out)).isTrue();
        return new MockMultipartFile("image","fixture.jpg","image/jpeg",out.toByteArray());
    }
    private void visionAnswer(String answer){
        when(vision.complete(any(),anyString(),anyString(),anyString(),any(byte[].class),anyString()))
            .thenReturn(new SpringAiVisionModelClient.Completion(answer,1,1));
    }
    private String exercise(){
        return "{\"action\":\"exercise.create\",\"date\":\""+day+
            "\",\"name\":\""+SENTINEL+"\",\"durationMinutes\":30,\"note\":\""+SENTINEL+"\"}";
    }
    @Test void refusesNonMealVisionBeforeDraftOrBusinessWrite() throws Exception {
        for(String answer:List.of(exercise(),
            "{\"action\":\"metric.create\",\"date\":\""+day+"\",\"weightKg\":70}")){
            visionAnswer(answer);
            var svc=service();
            var image=photo();
            assertThatThrownBy(()->svc.prepare("识别图片",image))
                .isInstanceOfSatisfying(ResponseStatusException.class,e->{
                    assertThat(e.getStatusCode()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
                    assertThat(e.getReason()).doesNotContain(SENTINEL);
                });
        }
        verifyNoInteractions(db,text);
    }
    @Test void preservesMealPreviewWithoutModelFreeTextOrFinalWrite() throws Exception {
        when(wellness.foods(anyString())).thenReturn(List.of());
        visionAnswer("{\"action\":\"meal.create\",\"date\":\""+day+
            "\",\"mealType\":\"LUNCH\",\"items\":[{\"name\":\"米饭\",\"grams\":100}],"+
            "\"note\":\""+SENTINEL+"\",\"arbitraryOcr\":\""+SENTINEL+"\"}");
        var preview=service().prepare("识别餐食",photo());
        assertThat(preview.action()).isEqualTo("meal.create");
        assertThat(json.writeValueAsString(preview)).doesNotContain(SENTINEL);
        verify(db).update(contains("INSERT INTO prp_wellness_ai_drafts"),eq(preview.draftId()),
            eq(17L),eq("meal.create"),argThat((String p)->!p.contains(SENTINEL)),anyString(),
            anyString(),any(java.sql.Timestamp.class));
        verifyNoMoreInteractions(db);
        owner(18);
        assertThatThrownBy(()->service().getDraft(preview.draftId()))
            .isInstanceOfSatisfying(ResponseStatusException.class,e->
                assertThat(e.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND));
        verify(db).queryForList(contains("WHERE id=? AND user_id=?"),eq(preview.draftId()),eq(18L));
    }
    @Test void retainsTextOnlyExercisePreview() {
        when(text.complete(any(),anyList(),eq(2500)))
            .thenReturn(new SpringAiStructuredModelClient.Completion(
                exercise().replace(SENTINEL,"步行"),1,1));
        var preview=service().prepare("步行30分钟",null);
        assertThat(preview.action()).isEqualTo("exercise.create");
        verify(db).update(contains("INSERT INTO prp_wellness_ai_drafts"),eq(preview.draftId()),
            eq(17L),eq("exercise.create"),anyString(),anyString(),anyString(),any(java.sql.Timestamp.class));
        verifyNoMoreInteractions(db);
        verifyNoInteractions(vision);
    }
}
