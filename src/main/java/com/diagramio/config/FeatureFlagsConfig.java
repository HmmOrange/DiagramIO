package com.diagramio.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Quy ước cờ đo ablation (ADR-016): {@code app.features.<vùng>.<tên>}, mặc định tắt, đổi bằng biến môi trường
 * rồi khởi động lại. Mỗi người tự khai báo record {@code @ConfigurationProperties} cho cờ của mình (đăng ký ở
 * lớp {@code *Config} của vùng đó, không gom vào lớp này) và chọn nhánh ở {@code config}, {@code api} hoặc
 * {@code infrastructure}, không rẽ nhánh trong {@code domain}.
 */
@Configuration
public class FeatureFlagsConfig {

    @Bean
    FeatureFlagsReporter featureFlagsReporter() {
        return new FeatureFlagsReporter();
    }
}
