package com.diagramio.config;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.HashMap;
import java.util.Map;
import java.util.SortedMap;
import java.util.TreeMap;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.boot.context.properties.source.ConfigurationProperty;
import org.springframework.boot.context.properties.source.ConfigurationPropertyName;
import org.springframework.boot.context.properties.source.ConfigurationPropertySource;
import org.springframework.boot.context.properties.source.ConfigurationPropertySources;
import org.springframework.boot.context.properties.source.IterableConfigurationPropertySource;
import org.springframework.context.ApplicationListener;
import org.springframework.core.env.ConfigurableEnvironment;

/**
 * Ghi một dòng log liệt kê các cờ ablation {@code app.features.*} đang có hiệu lực khi app sẵn sàng (ADR-016).
 *
 * <p>Notebook đo đọc lại dòng này để biết cấu hình thật của app, thay vì tin vào biến môi trường mà nó
 * nghĩ là đã truyền vào container. Cờ không xuất hiện nghĩa là đang ở giá trị mặc định (tắt).
 * Không cần đăng ký cờ ở đây: mọi khóa dưới {@code app.features} đều được liệt kê.
 */
public class FeatureFlagsReporter implements ApplicationListener<ApplicationReadyEvent> {

    /** Tiền tố dòng log; {@code notebooks/tools/bench_meta.py} tìm đúng chuỗi này. */
    static final String LOG_PREFIX = "Feature flags (app.features): ";

    private static final Logger log = LoggerFactory.getLogger(FeatureFlagsReporter.class);
    private static final ConfigurationPropertyName PREFIX = ConfigurationPropertyName.of("app.features");
    private static final ObjectMapper JSON = new ObjectMapper();

    @Override
    public void onApplicationEvent(ApplicationReadyEvent event) {
        log.info(logLine(collect(event.getApplicationContext().getEnvironment())));
    }

    /**
     * Các cờ đang có hiệu lực, khóa bỏ tiền tố {@code app.features.} (vd. {@code etag.enabled}), sắp theo tên.
     * Một cờ đặt ở nhiều nguồn (yml, biến môi trường...) chỉ lấy giá trị của nguồn ưu tiên cao nhất.
     */
    static SortedMap<String, String> collect(ConfigurableEnvironment environment) {
        // Khóa so sánh bỏ dấu '-': biến môi trường APP_FEATURES_DATA_SNAPSHOTDBCOPY và khóa yml
        // app.features.data.snapshot-db-copy là cùng một cờ.
        Map<String, String> values = new HashMap<>();
        Map<String, String> displayNames = new HashMap<>();
        // Nguồn được duyệt theo thứ tự ưu tiên giảm dần, nên giá trị gặp đầu tiên là giá trị có hiệu lực
        for (ConfigurationPropertySource source : ConfigurationPropertySources.get(environment)) {
            if (!(source instanceof IterableConfigurationPropertySource iterable)) {
                continue;
            }
            iterable.stream().filter(PREFIX::isAncestorOf).forEach(name -> {
                ConfigurationProperty property = source.getConfigurationProperty(name);
                if (property == null || property.getValue() == null) {
                    return;
                }
                String displayName = name.toString().substring(PREFIX.toString().length() + 1);
                String key = displayName.replace("-", "");
                values.putIfAbsent(key, environment.resolvePlaceholders(String.valueOf(property.getValue())));
                // Ưu tiên tên có dấu '-' (dạng viết trong yml) để dòng log dễ đối chiếu với ADR
                displayNames.merge(key, displayName, (old, candidate) ->
                        candidate.length() > old.length() ? candidate : old);
            });
        }
        SortedMap<String, String> flags = new TreeMap<>();
        values.forEach((key, value) -> flags.put(displayNames.get(key), value));
        return flags;
    }

    /** Dòng log dạng {@code Feature flags (app.features): {"etag.enabled":"true"}}; {@code {}} = tất cả mặc định. */
    static String logLine(SortedMap<String, String> flags) {
        try {
            return LOG_PREFIX + JSON.writeValueAsString(flags);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("Cannot serialize feature flags", e);
        }
    }
}
