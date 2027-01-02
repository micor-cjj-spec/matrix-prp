package com.matrix.prp.wellness;

import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.Arrays;
import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.Semaphore;
import javax.imageio.IIOImage;
import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.ImageWriteParam;
import javax.imageio.ImageWriter;
import javax.imageio.stream.MemoryCacheImageInputStream;
import javax.imageio.stream.MemoryCacheImageOutputStream;
import org.springframework.http.HttpStatus;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

/** Image ingest boundary for wellness vision. Never returns original upload bytes. */
final class WellnessImageNormalizer {
    static final String OUTPUT_MIME = "image/jpeg";
    private static final byte[] PNG = {(byte) 137, 80, 78, 71, 13, 10, 26, 10};
    private static final byte[] JPEG = {(byte) 255, (byte) 216, (byte) 255};
    private static final byte[] RIFF = {82, 73, 70, 70};
    private static final byte[] WEBP = {87, 69, 66, 80};
    private final Limits limits;
    private final Semaphore slots;

    record Limits(int uploadBytes, int edgePixels, long totalPixels, int jpegBytes) {
        Limits {
            if (uploadBytes < 1 || uploadBytes == Integer.MAX_VALUE || edgePixels < 1
                    || totalPixels < 1 || jpegBytes < 1) {
                throw new IllegalArgumentException("Image limits must be positive and bounded");
            }
        }
    }

    private enum Format {
        JPG("JPEG", "image/jpeg"), PNG_FILE("PNG", "image/png"), WEBP_FILE("WebP", "image/webp");
        final String imageIoName;
        final String mime;
        Format(String imageIoName, String mime) {
            this.imageIoName = imageIoName;
            this.mime = mime;
        }
    }

    WellnessImageNormalizer() {
        this(new Limits(3_000_000, 4096, 4_194_304L, 3_000_000), new Semaphore(1));
    }

    WellnessImageNormalizer(Limits limits, Semaphore slots) {
        this.limits = Objects.requireNonNull(limits);
        this.slots = Objects.requireNonNull(slots);
    }

    byte[] normalize(MultipartFile upload) {
        // Admission covers holding input, decoding and encoding, not the model/network call.
        if (!slots.tryAcquire()) {
            throw error(HttpStatus.SERVICE_UNAVAILABLE, "图片正忙，请稍后重试");
        }
        try {
            if (upload.getSize() > limits.uploadBytes()) throw tooLarge();
            byte[] source;
            try (var input = upload.getInputStream()) {
                source = input.readNBytes(limits.uploadBytes() + 1);
            }
            if (source.length > limits.uploadBytes()) throw tooLarge();
            Format format = format(source);
            String declared = upload.getContentType();
            if (declared != null) {
                declared = declared.split(";", 2)[0].strip().toLowerCase(Locale.ROOT);
                if (!declared.isEmpty() && !declared.equals("application/octet-stream")
                        && !declared.equals(format.mime)) {
                    throw error(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "图片声明格式与实际格式不符");
                }
            }
            return jpeg(read(source, format));
        } catch (ResponseStatusException e) {
            throw e;
        } catch (IOException | RuntimeException e) {
            // Do not expose parser details or upload contents.
            throw error(HttpStatus.BAD_REQUEST, "无法安全读取图片，请重新选择");
        } finally {
            slots.release();
        }
    }

    private static Format format(byte[] source) {
        if (matches(source, 0, JPEG)) return Format.JPG;
        if (matches(source, 0, PNG)) return Format.PNG_FILE;
        if (matches(source, 0, RIFF) && matches(source, 8, WEBP)) return Format.WEBP_FILE;
        throw error(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "图片仅支持 JPEG、PNG、WebP");
    }

    private static boolean matches(byte[] source, int offset, byte[] signature) {
        return source.length >= offset + signature.length
                && Arrays.mismatch(source, offset, offset + signature.length, signature, 0, signature.length) < 0;
    }

    private BufferedImage read(byte[] source, Format format) throws IOException {
        try (var input = new MemoryCacheImageInputStream(new ByteArrayInputStream(source))) {
            var readers = ImageIO.getImageReadersByFormatName(format.imageIoName);
            if (!readers.hasNext()) throw error(HttpStatus.SERVICE_UNAVAILABLE, "此图片格式暂不可用");
            // Only a matching supported decoder may inspect or decode this input.
            while (readers.hasNext()) {
                ImageReader reader = readers.next();
                try {
                    input.seek(0);
                    if (reader.getOriginatingProvider() == null
                            || !reader.getOriginatingProvider().canDecodeInput(input)) continue;
                    input.seek(0);
                    boolean[] warned = {false};
                    reader.addIIOReadWarningListener((ignored, warning) -> warned[0] = true);
                    reader.setInput(input, true, true);
                    int width = reader.getWidth(0);
                    int height = reader.getHeight(0);
                    if (width < 1 || height < 1) throw error(HttpStatus.BAD_REQUEST, "图片尺寸无效");
                    if (width > limits.edgePixels() || height > limits.edgePixels()
                            || (long) width * height > limits.totalPixels()) throw tooLarge();
                    BufferedImage decoded = reader.read(0);
                    if (warned[0] || decoded == null || decoded.getWidth() != width || decoded.getHeight() != height) {
                        throw error(HttpStatus.BAD_REQUEST, "无法安全读取图片，请重新选择");
                    }
                    return decoded;
                } finally {
                    reader.dispose();
                }
            }
            throw error(HttpStatus.BAD_REQUEST, "无法安全读取图片，请重新选择");
        }
    }

    private byte[] jpeg(BufferedImage decoded) throws IOException {
        // Use only the first raster in stored pixel order. Do not carry over EXIF
        // orientation, metadata, hidden transparent pixels, ICC profile or thumbnails.
        BufferedImage clean = new BufferedImage(decoded.getWidth(), decoded.getHeight(), BufferedImage.TYPE_INT_RGB);
        Graphics2D paint = clean.createGraphics();
        try {
            paint.setColor(Color.WHITE);
            paint.fillRect(0, 0, clean.getWidth(), clean.getHeight());
            paint.drawImage(decoded, 0, 0, null);
        } finally {
            paint.dispose();
        }
        var writers = ImageIO.getImageWritersByFormatName("JPEG");
        if (!writers.hasNext()) throw error(HttpStatus.SERVICE_UNAVAILABLE, "图片处理暂不可用");
        ImageWriter writer = writers.next();
        CappedOutput bytes = new CappedOutput(limits.jpegBytes());
        try (var output = new MemoryCacheImageOutputStream(bytes)) {
            writer.setOutput(output);
            ImageWriteParam param = writer.getDefaultWriteParam();
            param.setCompressionMode(ImageWriteParam.MODE_EXPLICIT);
            param.setCompressionQuality(0.90f);
            writer.write(null, new IIOImage(clean, null, null), param);
        } catch (IOException | RuntimeException e) {
            if (bytes.overflow) throw tooLarge();
            throw e;
        } finally {
            writer.dispose();
        }
        return bytes.result.toByteArray();
    }

    private static ResponseStatusException tooLarge() {
        return error(HttpStatus.PAYLOAD_TOO_LARGE, "图片字节数或尺寸超过限制");
    }

    private static ResponseStatusException error(HttpStatus status, String message) {
        return new ResponseStatusException(status, message);
    }

    private static final class CappedOutput extends OutputStream {
        final ByteArrayOutputStream result = new ByteArrayOutputStream();
        final int capacity;
        boolean overflow;

        CappedOutput(int capacity) { this.capacity = capacity; }

        private void requireSpace(int count) throws IOException {
            if (count > capacity - result.size()) {
                overflow = true;
                throw new IOException("Normalized image exceeds byte budget");
            }
        }

        @Override public void write(int b) throws IOException {
            requireSpace(1);
            result.write(b);
        }

        @Override public void write(byte[] b, int off, int len) throws IOException {
            Objects.checkFromIndexSize(off, len, b.length);
            requireSpace(len);
            result.write(b, off, len);
        }
    }
}
