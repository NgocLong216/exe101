package com.wego.wego_backend.service;

import com.wego.wego_backend.entity.User;
import com.wego.wego_backend.repository.UserRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

@Service
@RequiredArgsConstructor
public class UserNotificationService {

    private final UserRepository userRepository;
    private final ExpoNotificationService expoNotificationService;

    public void send(String firebaseUid, String title, String body) {
        userRepository.findById(firebaseUid).ifPresent(user -> send(user, title, body));
    }

    public void send(User user, String title, String body) {
        if (!Boolean.TRUE.equals(user.getNotificationsEnabled())) {
            return;
        }

        String token = user.getExpoPushToken();
        if (token == null || token.isBlank()) {
            return;
        }

        expoNotificationService.send(token, title, body);
    }
}
