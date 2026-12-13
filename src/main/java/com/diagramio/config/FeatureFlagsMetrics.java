package com.diagramio.config;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.binder.MeterBinder;
import java.util.SortedMap;
import org.springframework.core.env.ConfigurableEnvironment;

/**
 * Xuất cờ ablation {@code app.features.*} đang có hiệu lực thành metric dạng "info" (ADR-015, ADR-016):
 * {@code diagramio_feature_flag{name="readmodel.access",value="true"} 1}.
 *
 * <p>Mỗi cờ một chuỗi thời gian, giá trị luôn là 1; trạng thái nằm ở nhãn {@code value} để dùng chung cho
 * cờ boolean, số và chuỗi. Nhờ vậy đồ thị Prometheus tự cho biết lúc đo đang bật cờ nào. Cờ chỉ đổi khi
 * khởi động lại (ADR-016), nên đọc một lần là đủ; số chuỗi thời gian bằng số cờ, không tăng theo tải.
 */
public class FeatureFlagsMetrics implements MeterBinder {

    static final String METRIC = "diagramio.feature.flag";

    private final SortedMap<String, String> flags;

    public FeatureFlagsMetrics(ConfigurableEnvironment environment) {
        this.flags = FeatureFlagsReporter.collect(environment);
    }

    @Override
    public void bindTo(MeterRegistry registry) {
        flags.forEach((name, value) -> Gauge.builder(METRIC, () -> 1)
                .description("Cờ ablation app.features.* đang có hiệu lực (giá trị ở nhãn value)")
                .tag("name", name)
                .tag("value", value)
                .strongReference(true)
                .register(registry));
    }
}
