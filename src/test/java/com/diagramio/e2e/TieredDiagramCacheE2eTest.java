package com.diagramio.e2e;

import org.springframework.test.context.TestPropertySource;

/** Các kịch bản của {@link DiagramCacheE2eTest} với cache hai tầng: bộ nhớ instance rồi Redis (ADR-006). */
@TestPropertySource(properties = "app.features.cache.mode=tiered")
class TieredDiagramCacheE2eTest extends DiagramCacheE2eTest {
}
