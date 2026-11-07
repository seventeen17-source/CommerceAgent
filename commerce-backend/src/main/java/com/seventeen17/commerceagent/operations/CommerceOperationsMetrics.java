package com.seventeen17.commerceagent.operations;

import java.time.Instant;

/** Current commerce-side queue sizes shown on the operator dashboard. */
public record CommerceOperationsMetrics(long openSupportTickets, long pendingApprovals, Instant asOf) {}
