package com.wego.wego_backend.service;

import com.wego.wego_backend.constant.GroupMemberStatus;
import com.wego.wego_backend.entity.Group;
import com.wego.wego_backend.entity.GroupMember;
import com.wego.wego_backend.repository.GroupMemberRepository;
import com.wego.wego_backend.repository.GroupRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.List;

@Service
@RequiredArgsConstructor
public class MeetNotificationScheduler {

    private final GroupRepository groupRepository;
    private final GroupMemberRepository groupMemberRepository;
    private final UserNotificationService userNotificationService;

    @Scheduled(fixedRate = 60000)
    public void notifyMeet() {
        LocalDateTime now = LocalDateTime.now();

        for (Group group : groupRepository.findAll()) {
            if (group.getMeetingTime() == null
                    || Boolean.TRUE.equals(group.getMeetNotificationSent())) {
                continue;
            }

            LocalDateTime reminderTime = group.getMeetingTime().minusMinutes(30);
            if (reminderTime.isAfter(now)) {
                continue;
            }

            if (!group.getMeetingTime().isAfter(now)) {
                group.setMeetNotificationSent(true);
                groupRepository.save(group);
                continue;
            }

            List<GroupMember> members =
                    groupMemberRepository.findByGroup_IdAndStatus(
                            group.getId(),
                            GroupMemberStatus.ACCEPTED
                    );

            for (GroupMember member : members) {
                userNotificationService.send(
                        member.getUserFirebaseUid(),
                        "Lịch hẹn bắt đầu sau 30 phút",
                        "Nhóm " + group.getTitle() + " sẽ bắt đầu lịch hẹn sau 30 phút"
                );
            }

            group.setMeetNotificationSent(true);
            groupRepository.save(group);
        }
    }
}
