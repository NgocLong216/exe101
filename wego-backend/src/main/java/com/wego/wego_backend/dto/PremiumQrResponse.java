package com.wego.wego_backend.dto;

import java.time.LocalDateTime;

public record PremiumQrResponse(String redeemUrl, String qrCodeDataUrl, LocalDateTime expiresAt, int premiumDays) {}
