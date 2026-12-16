package com.diagramio.infrastructure.diagram;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.diagramio.domain.diagram.Diagram;
import com.diagramio.domain.diagram.DiagramData;
import com.diagramio.domain.diagram.DiagramType;
import java.time.Instant;
import java.util.Arrays;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class DiagramBinaryCodecTest {

    @Test
    void roundTripKeepsEveryFieldIncludingUnicodeAndNanoseconds() {
        Instant created = Instant.parse("2026-12-13T10:00:00.123456789Z");
        Diagram diagram = new Diagram(UUID.randomUUID(), "Sơ đồ lớp ✓", DiagramType.UML,
                DiagramData.fromStorage("{\"nodes\": [{\"label\": \"Người dùng 😀\"}], \"edges\": []}"), 7, true,
                UUID.randomUUID(), UUID.randomUUID(), created, created.plusMillis(5));

        assertThat(DiagramBinaryCodec.decode(DiagramBinaryCodec.encode(diagram)))
                .usingRecursiveComparison().isEqualTo(diagram);
    }

    @Test
    void roundTripKeepsNulls() {
        Diagram diagram = new Diagram(UUID.randomUUID(), null, null, null, 1, false, null, null, null, null);

        assertThat(DiagramBinaryCodec.decode(DiagramBinaryCodec.encode(diagram)))
                .usingRecursiveComparison().isEqualTo(diagram);
    }

    @Test
    void otherFormatDecodesToNullAndTruncatedDataThrows() {
        byte[] bytes = DiagramBinaryCodec.encode(new Diagram(UUID.randomUUID(), "t", DiagramType.ERD,
                DiagramData.EMPTY, 1, false, null, null, null, null));

        byte[] otherFormat = bytes.clone();
        otherFormat[0] = (byte) (DiagramBinaryCodec.FORMAT + 1);
        assertThat(DiagramBinaryCodec.decode(otherFormat)).isNull();

        assertThatThrownBy(() -> DiagramBinaryCodec.decode(Arrays.copyOf(bytes, bytes.length / 2)))
                .isInstanceOf(RuntimeException.class);
    }
}
