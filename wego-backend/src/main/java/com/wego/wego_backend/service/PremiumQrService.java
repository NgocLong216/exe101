package com.wego.wego_backend.service;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.client.j2se.MatrixToImageWriter;
import com.google.zxing.common.BitMatrix;
import com.wego.wego_backend.dto.PremiumQrResponse;
import com.wego.wego_backend.dto.PremiumRedeemResponse;
import com.wego.wego_backend.entity.PremiumQrCode;
import com.wego.wego_backend.entity.User;
import com.wego.wego_backend.repository.PremiumQrCodeRepository;
import com.wego.wego_backend.repository.UserRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.util.Base64;

@Service
@RequiredArgsConstructor
public class PremiumQrService {
    private static final int PREMIUM_DAYS = 7;
    private static final SecureRandom RANDOM = new SecureRandom();

    private final PremiumQrCodeRepository qrRepository;
    private final UserRepository userRepository;
    private final AdminService adminService;

    public PremiumQrResponse create(String adminUid) {
        adminService.requireAdmin(adminUid);
        byte[] tokenBytes = new byte[32];
        RANDOM.nextBytes(tokenBytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(tokenBytes);
        LocalDateTime expiresAt = LocalDateTime.now().plusWeeks(2);

        PremiumQrCode code = new PremiumQrCode();
        code.setTokenHash(hash(token));
        code.setPremiumDays(PREMIUM_DAYS);
        code.setCreatedAt(LocalDateTime.now());
        code.setExpiresAt(expiresAt);
        code.setCreatedBy(adminUid);
        qrRepository.save(code);

        String redeemUrl = "https://wego-ten.vercel.app/premium/redeem?token=" + token;
        return new PremiumQrResponse(redeemUrl, toQrDataUrl(redeemUrl), expiresAt, PREMIUM_DAYS);
    }

    @Transactional
    public PremiumRedeemResponse redeem(String firebaseUid, String token) {
        PremiumQrCode code = qrRepository.findByTokenHash(hash(token))
                .orElseThrow(() -> new IllegalArgumentException("Mã QR không hợp lệ."));
        LocalDateTime now = LocalDateTime.now();
        if (code.getRedeemedAt() != null) throw new IllegalStateException("Mã QR đã được sử dụng.");
        if (!code.getExpiresAt().isAfter(now)) throw new IllegalStateException("Mã QR đã hết hạn.");

        User user = userRepository.findById(firebaseUid)
                .orElseThrow(() -> new IllegalArgumentException("Không tìm thấy tài khoản."));
        LocalDateTime currentExpiry = user.getPlanExpiresAt();
        LocalDateTime base = currentExpiry != null && currentExpiry.isAfter(now) ? currentExpiry : now;
        user.setPlan("PLUS");
        user.setPlanExpiresAt(base.plusDays(code.getPremiumDays()));
        userRepository.save(user);

        code.setRedeemedAt(now);
        code.setRedeemedBy(firebaseUid);
        qrRepository.save(code);
        return new PremiumRedeemResponse(user.getPlan(), user.getPlanExpiresAt());
    }

    private String toQrDataUrl(String value) {
        try {
            BitMatrix matrix = new com.google.zxing.qrcode.QRCodeWriter().encode(value, BarcodeFormat.QR_CODE, 512, 512);
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            MatrixToImageWriter.writeToStream(matrix, "PNG", output);
            return "data:image/png;base64," + Base64.getEncoder().encodeToString(output.toByteArray());
        } catch (Exception e) {
            throw new IllegalStateException("Không thể tạo ảnh QR.", e);
        }
    }

    private String hash(String token) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(digest);
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }
}
