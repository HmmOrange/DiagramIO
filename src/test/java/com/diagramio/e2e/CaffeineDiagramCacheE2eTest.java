package com.diagramio.e2e;

import org.springframework.test.context.TestPropertySource;

/** Các kịch bản của {@link DiagramCacheE2eTest} với cache trong bộ nhớ từng instance (ADR-006). */
@TestPropertySource(properties = "app.features.cache.mode=caffeine")
class CaffeineDiagramCacheE2eTest extends DiagramCacheE2eTest {

    @Override
    protected boolean usesRedis() {
        return false;
    }
}
