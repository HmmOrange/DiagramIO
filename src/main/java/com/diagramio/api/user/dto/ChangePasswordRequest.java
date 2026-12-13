package com.diagramio.api.user.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record ChangePasswordRequest(
        @NotBlank @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String currentPassword,
        @NotBlank @Size(min = 8, max = 72)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String newPassword) {
}
