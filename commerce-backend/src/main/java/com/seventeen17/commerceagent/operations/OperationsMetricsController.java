package com.seventeen17.commerceagent.operations;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** Operator-only aggregate metrics; no owner-scoped business record is returned. */
@RestController
@RequestMapping("/api/v1/operations")
public class OperationsMetricsController {

    private final OperationsMetricsService service;

    public OperationsMetricsController(OperationsMetricsService service) {
        this.service = service;
    }

    @GetMapping("/metrics")
    public CommerceOperationsMetrics metrics() {
        return service.current();
    }
}
