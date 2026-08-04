package com.wego.wego_backend.controller;

import com.wego.wego_backend.dto.*;
import com.wego.wego_backend.service.PremiumQrService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;

@RestController
@RequiredArgsConstructor
public class PremiumQrController {
    private final PremiumQrService premiumQrService;

    @PostMapping("/api/admin/premium-qr")
    public PremiumQrResponse create(Authentication authentication) {
        return premiumQrService.create(authentication.getName());
    }

    @PostMapping("/api/premium/redeem")
    public ResponseEntity<?> redeem(@Valid @RequestBody PremiumRedeemRequest request, Authentication authentication) {
        try {
            return ResponseEntity.ok(premiumQrService.redeem(authentication.getName(), request.token()));
        } catch (IllegalArgumentException | IllegalStateException e) {
            return ResponseEntity.badRequest().body(e.getMessage());
        }
    }
}
