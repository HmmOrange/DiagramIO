package com.diagramio.domain;

import java.util.UUID;

/**
 * Cấp id mới cho thực thể. Id do ứng dụng sinh (không phải DB) và tăng dần theo thời gian
 * để chỉ mục khóa chính được ghi vào cuối cây. Cài đặt nằm ở tầng infrastructure.
 */
public interface IdGenerator {

    UUID next();
}
