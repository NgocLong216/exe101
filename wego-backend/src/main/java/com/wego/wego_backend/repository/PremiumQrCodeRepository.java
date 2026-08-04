package com.wego.wego_backend.repository;

import com.wego.wego_backend.entity.PremiumQrCode;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;

import java.util.Optional;
import java.util.UUID;

public interface PremiumQrCodeRepository extends JpaRepository<PremiumQrCode, UUID> {
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    Optional<PremiumQrCode> findByTokenHash(String tokenHash);
}
