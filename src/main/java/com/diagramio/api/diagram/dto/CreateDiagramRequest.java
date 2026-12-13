package com.diagramio.api.diagram.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/** Sơ đồ mới luôn riêng tư và có data mặc định; muốn công khai thì owner gọi PUT sau khi tạo. */
public record CreateDiagramRequest(
        @NotBlank @Size(min = 1, max = 255)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String title,
        @NotNull @Pattern(regexp = "UML|ERD") String diagramType) {
}
