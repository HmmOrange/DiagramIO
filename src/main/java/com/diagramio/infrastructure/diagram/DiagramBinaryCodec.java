package com.diagramio.infrastructure.diagram;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.UUID;

/**
 * Mã hóa {@link Diagram} thành byte để lưu ở Redis (ADR-006). Định dạng nhị phân gọn: JSON của sơ đồ ghi nguyên
 * dạng UTF-8 (không bọc thêm JSON hay Base64), các trường còn lại có độ dài cố định.
 *
 * <p>Byte đầu là phiên bản định dạng. Khi đổi định dạng thì tăng {@link #FORMAT}: entry cũ đọc ra sẽ bị coi là
 * miss rồi được ghi đè, không cần xóa Redis lúc triển khai.
 */
final class DiagramBinaryCodec {

    static final byte FORMAT = 1;

    private DiagramBinaryCodec() {
    }

    static byte[] encode(Diagram diagram) {
        byte[] json = diagram.getData() == null ? null : diagram.getData().json().getBytes(StandardCharsets.UTF_8);
        ByteArrayOutputStream buffer = new ByteArrayOutputStream(128 + (json == null ? 0 : json.length));
        try (DataOutputStream out = new DataOutputStream(buffer)) {
            out.writeByte(FORMAT);
            writeUuid(out, diagram.getId());
            writeInteger(out, diagram.getVersion());
            out.writeBoolean(diagram.isPublic());
            writeString(out, diagram.getTitle());
            writeString(out, diagram.getDiagramType() == null ? null : diagram.getDiagramType().name());
            writeBytes(out, json);
            writeUuid(out, diagram.getOwnerId());
            writeUuid(out, diagram.getUpdatedBy());
            writeInstant(out, diagram.getCreatedAt());
            writeInstant(out, diagram.getUpdatedAt());
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        return buffer.toByteArray();
    }

    /** Giải mã; {@code null} nếu định dạng khác phiên bản hiện tại. Dữ liệu hỏng thì ném lỗi. */
    static Diagram decode(byte[] bytes) {
        try (DataInputStream in = new DataInputStream(new ByteArrayInputStream(bytes))) {
            if (in.readByte() != FORMAT) {
                return null;
            }
            UUID id = readUuid(in);
            Integer version = readInteger(in);
            boolean isPublic = in.readBoolean();
            String title = readString(in);
            String type = readString(in);
            byte[] json = readBytes(in);
            UUID ownerId = readUuid(in);
            UUID updatedBy = readUuid(in);
            Instant createdAt = readInstant(in);
            Instant updatedAt = readInstant(in);
            return new Diagram(id, title, type == null ? null : DiagramType.valueOf(type),
                    json == null ? null : DiagramData.fromStorage(new String(json, StandardCharsets.UTF_8)),
                    version, isPublic, ownerId, updatedBy, createdAt, updatedAt);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static void writeUuid(DataOutputStream out, UUID value) throws IOException {
        out.writeBoolean(value != null);
        if (value != null) {
            out.writeLong(value.getMostSignificantBits());
            out.writeLong(value.getLeastSignificantBits());
        }
    }

    private static UUID readUuid(DataInputStream in) throws IOException {
        return in.readBoolean() ? new UUID(in.readLong(), in.readLong()) : null;
    }

    private static void writeInteger(DataOutputStream out, Integer value) throws IOException {
        out.writeBoolean(value != null);
        if (value != null) {
            out.writeInt(value);
        }
    }

    private static Integer readInteger(DataInputStream in) throws IOException {
        return in.readBoolean() ? in.readInt() : null;
    }

    private static void writeString(DataOutputStream out, String value) throws IOException {
        writeBytes(out, value == null ? null : value.getBytes(StandardCharsets.UTF_8));
    }

    private static String readString(DataInputStream in) throws IOException {
        byte[] bytes = readBytes(in);
        return bytes == null ? null : new String(bytes, StandardCharsets.UTF_8);
    }

    private static void writeBytes(DataOutputStream out, byte[] value) throws IOException {
        out.writeInt(value == null ? -1 : value.length);
        if (value != null) {
            out.write(value);
        }
    }

    private static byte[] readBytes(DataInputStream in) throws IOException {
        int length = in.readInt();
        if (length < 0) {
            return null;
        }
        byte[] bytes = new byte[length];
        in.readFully(bytes);
        return bytes;
    }

    private static void writeInstant(DataOutputStream out, Instant value) throws IOException {
        out.writeBoolean(value != null);
        if (value != null) {
            out.writeLong(value.getEpochSecond());
            out.writeInt(value.getNano());
        }
    }

    private static Instant readInstant(DataInputStream in) throws IOException {
        return in.readBoolean() ? Instant.ofEpochSecond(in.readLong(), in.readInt()) : null;
    }
}
