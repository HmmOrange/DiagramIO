package com.diagramio.api.auth.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;

public record LoginRequest(
        @NotBlank @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String email,
        @NotBlank @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String password) {
}
