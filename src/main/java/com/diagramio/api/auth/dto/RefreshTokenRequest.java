package com.diagramio.api.auth.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;

/** Dùng cho cả refresh-token và logout. */
public record RefreshTokenRequest(
        @NotBlank @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String refreshToken) {
}
