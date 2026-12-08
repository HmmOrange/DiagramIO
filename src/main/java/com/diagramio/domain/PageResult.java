package com.diagramio.domain;

import java.util.List;
import java.util.function.Function;

/** Một trang kết quả kèm tổng số phần tử, để lấy cả hai trong một lần gọi repository. */
public record PageResult<T>(List<T> content, int page, int size, long totalElements) {

    public int totalPages() {
        return totalElements == 0 ? 0 : (int) Math.ceil((double) totalElements / size);
    }

    public <R> PageResult<R> map(Function<? super T, ? extends R> mapper) {
        return new PageResult<>(content.stream().<R>map(mapper).toList(), page, size, totalElements);
    }
}
