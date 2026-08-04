package com.wego.wego_backend.dto;

import java.time.LocalDateTime;

public record PremiumRedeemResponse(String plan, LocalDateTime planExpiresAt) {}
