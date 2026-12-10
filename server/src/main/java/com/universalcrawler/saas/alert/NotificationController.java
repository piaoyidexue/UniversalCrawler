package com.universalcrawler.saas.alert;

import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/notifications")
@RequiredArgsConstructor
public class NotificationController {

    private final NotificationService notificationService;

    @GetMapping
    public PageResponse<BizNotification> list(@AuthenticationPrincipal CurrentUser current,
            @RequestParam(name = "is_read", required = false) Boolean isRead,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return notificationService.list(current, isRead, page, size);
    }

    @GetMapping("/unread-count")
    public Map<String, Object> unreadCount(@AuthenticationPrincipal CurrentUser current) {
        return notificationService.unreadCount(current);
    }

    @PostMapping("/{id}/read")
    public BizNotification markRead(@AuthenticationPrincipal CurrentUser current,
            @PathVariable long id) {
        return notificationService.markRead(current, id);
    }

    @PostMapping("/read-all")
    public Map<String, Object> markAllRead(@AuthenticationPrincipal CurrentUser current) {
        return notificationService.markAllRead(current);
    }
}