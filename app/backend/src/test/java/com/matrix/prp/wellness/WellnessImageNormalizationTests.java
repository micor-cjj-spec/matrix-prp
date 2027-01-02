package com.matrix.prp.wellness;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.matrix.prp.ai.AiProviderCatalog;
import com.matrix.prp.ai.AiSettingsService;
import com.matrix.prp.ai.AiStore;
import com.matrix.prp.ai.SpringAiStructuredModelClient;
import com.matrix.prp.ai.SpringAiVisionModelClient;
import com.matrix.prp.auth.model.UserProfile;
import com.matrix.prp.wellness.WellnessModels.Profile;
import java.awt.Color;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.Semaphore;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.ArgumentCaptor;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.server.ResponseStatusException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class WellnessImageNormalizationTests {
    private static final String MARKER = "PRP_SYNTHETIC_METADATA_MARKER_20261216";
    private static final int WIDTH = 96;
    private static final int HEIGHT = 64;
    private static final int BYTE_LIMIT = 100_000;
    private static final String JPEG = "image/jpeg";
    private static final String PNG = "image/png";

    private final JdbcTemplate db = mock(JdbcTemplate.class);
    private final WellnessService wellness = mock(WellnessService.class);
    private final AiSettingsService settings = mock(AiSettingsService.class);
    private final AiStore usage = mock(AiStore.class);
    private final SpringAiStructuredModelClient text = mock(SpringAiStructuredModelClient.class);
    private final SpringAiVisionModelClient vision = mock(SpringAiVisionModelClient.class);

    @BeforeEach void owner() {
        SecurityContextHolder.getContext().setAuthentication(
                new UsernamePasswordAuthenticationToken(new UserProfile(17,"synthetic","Synthetic"),null,List.of()));
    }

    @AfterEach void cleanup() { SecurityContextHolder.clearContext(); }

    @ParameterizedTest
    @CsvSource({"jpg,image/jpeg", "png,image/png", "webp,image/webp"})
    void sendsOnlyFreshMetadataFreeJpegToMockVision(String extension, String declared) throws IOException {
        var source = fixture(extension);
        accepted(service(new WellnessImageNormalizer()), new MockMultipartFile("image", "plate." + extension, declared, source), source);
    }

    @Test void supportsGenericMultipartMimeForAnOrdinaryPng() throws IOException {
        var source = fixture("png");
        accepted(service(new WellnessImageNormalizer()),
                new MockMultipartFile("image","plate.png","application/octet-stream",source), source);
    }

    @Test void refusesOrdinaryPngDeclaredJpegBeforeCallingAnyProviderOrWritingData() throws IOException {
        rejected(service(new WellnessImageNormalizer()), plate("png", JPEG), HttpStatus.UNSUPPORTED_MEDIA_TYPE);
    }

    @Test void rejectsAnOrdinaryPhotoOverTheTestByteBudget() throws IOException {
        var photo = plate("jpg", JPEG);
        var n = normalizer((int) photo.getSize() - 1, WIDTH, WIDTH * HEIGHT, BYTE_LIMIT, new Semaphore(1));
        rejected(service(n), photo, HttpStatus.PAYLOAD_TOO_LARGE);
    }

    @Test void enforcesTheReadBudgetEvenIfReportedSizeIsSmaller() throws IOException {
        byte[] bytes = fixture("png");
        var photo = new MockMultipartFile("image","plate.png",PNG,bytes) {
            @Override public long getSize() { return 1; }
        };
        var n = normalizer(bytes.length - 1, WIDTH, WIDTH * HEIGHT, BYTE_LIMIT, new Semaphore(1));
        rejected(service(n), photo, HttpStatus.PAYLOAD_TOO_LARGE);
    }

    @Test void refusesAnOrdinaryPhotoAboveTheTestEdgeBudget() throws IOException {
        var n = normalizer(BYTE_LIMIT, WIDTH - 1, WIDTH * HEIGHT, BYTE_LIMIT, new Semaphore(1));
        rejected(service(n), plate("jpg", JPEG), HttpStatus.PAYLOAD_TOO_LARGE);
    }

    @Test void refusesAnOrdinaryPhotoAboveTheTestPixelBudget() throws IOException {
        var n = normalizer(BYTE_LIMIT, WIDTH, WIDTH * HEIGHT - 1L, BYTE_LIMIT, new Semaphore(1));
        rejected(service(n), plate("png", PNG), HttpStatus.PAYLOAD_TOO_LARGE);
    }

    @Test void rejectsAnOrdinaryPhotoThatCannotFitTheTestJpegOutputBudget() throws IOException {
        var n = normalizer(BYTE_LIMIT, WIDTH, WIDTH * HEIGHT, 64, new Semaphore(1));
        rejected(service(n), plate("webp", "image/webp"), HttpStatus.PAYLOAD_TOO_LARGE);
    }

    @Test void returnsBusyWhenProcessingSlotIsOccupiedWithoutCallingAnyProvider() throws IOException {
        var slots = new Semaphore(1);
        assertThat(slots.tryAcquire()).isTrue();
        try {
            var n = normalizer(BYTE_LIMIT, WIDTH, WIDTH * HEIGHT, BYTE_LIMIT, slots);
            rejected(service(n), plate("png", PNG), HttpStatus.SERVICE_UNAVAILABLE);
        } finally {
            slots.release();
        }
    }

    @Test void releasesTheProcessingSlotAfterARejectedInput() throws IOException {
        var n = normalizer(BYTE_LIMIT, WIDTH, WIDTH * HEIGHT, BYTE_LIMIT, new Semaphore(1));
        var s = service(n);
        rejected(s, plate("png", JPEG), HttpStatus.UNSUPPORTED_MEDIA_TYPE);
        byte[] source = fixture("png");
        accepted(s,new MockMultipartFile("image","plate.png",PNG,source),source);
    }

    private static WellnessImageNormalizer normalizer(int input, int edge, long pixels, int output, Semaphore slots) {
        return new WellnessImageNormalizer(new WellnessImageNormalizer.Limits(input,edge,pixels,output),slots);
    }

    private static byte[] fixture(String extension) throws IOException {
        // Synthetic geometry only. The marker is an ordinary EXIF ImageDescription or PNG tEXt.
        try (var in=WellnessImageNormalizationTests.class.getResourceAsStream("/wellness/privacy/plate." + extension)) {
            if (in == null) throw new IOException("Missing synthetic image fixture");
            return in.readAllBytes();
        }
    }

    private static MockMultipartFile plate(String extension, String declared) throws IOException {
        return new MockMultipartFile("image","plate." + extension,declared,fixture(extension));
    }

    private WellnessAiDraftService service(WellnessImageNormalizer n) {
        return new WellnessAiDraftService(db,wellness,settings,usage,new ObjectMapper(),text,true,
                vision,true,200,1000,250000,1000000,n);
    }

    private void rejected(WellnessAiDraftService s, MockMultipartFile file, HttpStatus status) {
        assertThatThrownBy(() -> s.prepare("识别餐食",file))
                .isInstanceOfSatisfying(ResponseStatusException.class, e -> assertThat(e.getStatusCode()).isEqualTo(status));
        verifyNoInteractions(vision,text,settings,usage,db,wellness);
    }

    private void accepted(WellnessAiDraftService s, MockMultipartFile file, byte[] source) throws IOException {
        assertThat(new String(source, StandardCharsets.ISO_8859_1)).contains(MARKER);
        when(settings.resolve(17L)).thenReturn(new AiSettingsService.Runtime(
                AiProviderCatalog.require("openai"),"gpt-4.1-mini","synthetic-key",false));
        when(wellness.profile()).thenReturn(new Profile(null,"Asia/Shanghai"));
        when(wellness.foods(anyString())).thenReturn(List.of());
        var day=LocalDate.now(ZoneId.of("Asia/Shanghai"));
        when(vision.complete(any(),anyString(),anyString(),anyString(),any(byte[].class),anyString()))
                .thenReturn(new SpringAiVisionModelClient.Completion(
                        "{\"action\":\"meal.create\",\"date\":\""+day+"\",\"mealType\":\"LUNCH\","
                                +"\"items\":[{\"name\":\"米饭\",\"grams\":100}]}",1,1));

        var preview=s.prepare("识别餐食",file);
        assertThat(preview.action()).isEqualTo("meal.create");
        var image=ArgumentCaptor.forClass(byte[].class);
        verify(vision).complete(any(),anyString(),anyString(),anyString(),image.capture(),eq(JPEG));
        byte[] sent=image.getValue();
        assertThat(Arrays.equals(source,sent)).isFalse();
        assertThat(sent[0] & 255).isEqualTo(255);
        assertThat(sent[1] & 255).isEqualTo(216);
        assertThat(new String(sent, StandardCharsets.ISO_8859_1)).doesNotContain(MARKER);
        var raster=ImageIO.read(new ByteArrayInputStream(sent));
        assertThat(raster.getWidth()).isEqualTo(WIDTH);
        assertThat(raster.getHeight()).isEqualTo(HEIGHT);
        var corner=new Color(raster.getRGB(0,0));
        assertThat(corner.getRed()).isGreaterThan(235);
        assertThat(corner.getGreen()).isGreaterThan(235);
        assertThat(corner.getBlue()).isGreaterThan(235);
        verify(db).update(contains("INSERT INTO prp_wellness_ai_drafts"),eq(preview.draftId()),
                eq(17L),eq("meal.create"),anyString(),anyString(),anyString(),any(java.sql.Timestamp.class));
        verifyNoMoreInteractions(db,vision);
        verifyNoInteractions(text);
    }
}
