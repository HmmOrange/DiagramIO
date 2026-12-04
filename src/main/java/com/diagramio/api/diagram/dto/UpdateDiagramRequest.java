package com.diagramio.api.diagram.dto;

import com.fasterxml.jackson.databind.JsonNode;
import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record UpdateDiagramRequest(
        @NotBlank @Size(min = 1, max = 255)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED)
        String title,
        @NotNull @Pattern(regexp = "UML|ERD") String diagramType,
        @NotNull Integer version,
        @NotNull
        @Schema(types = "object", implementation = Object.class, example = "{\"nodes\": [], \"edges\": []}")
        JsonNode data,
        @Schema(types = {"boolean", "null"},
                description = "Chỉ chủ sơ đồ được đổi. Bỏ trống hoặc gửi null thì giữ nguyên trạng thái công khai.")
        Boolean isPublic) {
}
