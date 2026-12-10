package com.universalcrawler.saas.alert;

import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 站内通知中心：列表 / 未读数 / 已读。 */
@Service
@RequiredArgsConstructor
public class NotificationService {

    private final NotificationRepository notificationRepository;

    @Transactional(readOnly = true)
    public PageResponse<BizNotification> list(CurrentUser current, Boolean isRead,
            int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100),
                Sort.by(Sort.Direction.DESC, "id"));
        return PageResponse.of(notificationRepository.search(current.tenantId(), isRead, pageable));
    }

    @Transactional(readOnly = true)
    public Map<String, Object> unreadCount(CurrentUser current) {
        return Map.of("unread", notificationRepository.countByTenantIdAndIsReadFalse(current.tenantId()));
    }

    @Transactional
    public BizNotification markRead(CurrentUser current, long id) {
        BizNotification notification = notificationRepository
                .findByIdAndTenantId(id, current.tenantId())
                .orElseThrow(() -> ApiException.notFound("通知不存在"));
        notification.setIsRead(true);
        return notification;
    }

    @Transactional
    public Map<String, Object> markAllRead(CurrentUser current) {
        int updated = notificationRepository.markAllRead(current.tenantId());
        return Map.of("updated", updated);
    }
}