package com.seventeen17.commerceagent.operations;

import java.time.Clock;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** Reads cross-owner aggregate counts without exposing any customer's ticket or approval payload. */
@Service
public class OperationsMetricsService {

    private final JdbcTemplate jdbcTemplate;
    private final Clock clock;

    public OperationsMetricsService(JdbcTemplate jdbcTemplate, Clock clock) {
        this.jdbcTemplate = jdbcTemplate;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public CommerceOperationsMetrics current() {
        Long openTickets = jdbcTemplate.queryForObject(
                "select count(*) from commerce.support_tickets where status in ('OPEN', 'IN_PROGRESS')", Long.class);
        Long pendingApprovals = jdbcTemplate.queryForObject(
                "select count(*) from commerce.approval_requests where status = 'PENDING'", Long.class);
        return new CommerceOperationsMetrics(
                openTickets == null ? 0 : openTickets,
                pendingApprovals == null ? 0 : pendingApprovals,
                clock.instant());
    }
}
