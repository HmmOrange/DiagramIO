package com.diagramio.infrastructure;

import com.diagramio.domain.IdGenerator;
import com.github.f4b6a3.uuid.UuidCreator;
import java.util.UUID;
import org.springframework.stereotype.Component;

/** Sinh UUIDv7 (RFC 9562): 48 bit thời gian theo mili giây ở đầu, nên id sinh sau luôn lớn hơn id sinh trước. */
@Component
public class UuidV7IdGenerator implements IdGenerator {

    @Override
    public UUID next() {
        return UuidCreator.getTimeOrderedEpoch();
    }
}
