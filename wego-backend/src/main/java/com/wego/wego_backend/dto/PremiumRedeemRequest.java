package com.wego.wego_backend.dto;

import jakarta.validation.constraints.NotBlank;

public record PremiumRedeemRequest(@NotBlank String token) {}
