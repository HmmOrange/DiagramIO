package com.diagramio.api.auth.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record RegisterRequest(
        @NotBlank @Size(max = 50)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String username,
        @NotBlank @Email @Size(max = 255)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED, format = "email") String email,
        @NotBlank @Size(min = 8, max = 72)
        @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String password) {
}
