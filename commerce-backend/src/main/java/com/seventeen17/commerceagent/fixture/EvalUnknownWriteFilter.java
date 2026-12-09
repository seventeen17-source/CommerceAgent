package com.seventeen17.commerceagent.fixture;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import org.springframework.context.annotation.Profile;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.util.ContentCachingResponseWrapper;

/**
 * T064: the "write outcome unknown" world.
 *
 * <p>The refund write has to actually commit, and the caller still has to be told nothing: that
 * combination is what makes a blind retry dangerous. A {@code preHandle} throw cannot produce it
 * (the write never happens), and changing the controller would put an eval-only branch in production
 * code. So the response is buffered at the servlet boundary, the chain runs to completion (the
 * transaction commits), and only then is the buffered acknowledgement replaced by a 503.
 *
 * <p>Profile-gated like every other fixture bean: a deployed service has no such filter.
 */
@Component
@Profile({"test", "eval"})
@Order(Ordered.HIGHEST_PRECEDENCE)
class EvalUnknownWriteFilter extends OncePerRequestFilter {

    private static final String REFUND_PATH = "/api/v1/refunds";

    private final EvalFaultInjection faults;

    EvalUnknownWriteFilter(EvalFaultInjection faults) {
        this.faults = faults;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        boolean target = faults.refundWriteUnknown()
                && "POST".equals(request.getMethod())
                && request.getRequestURI().endsWith(REFUND_PATH);
        if (!target) {
            chain.doFilter(request, response);
            return;
        }

        ContentCachingResponseWrapper buffered = new ContentCachingResponseWrapper(response);
        chain.doFilter(request, buffered);
        if (buffered.getStatus() < 300) {
            // The row is committed. Replace the acknowledgement with an unknown outcome.
            buffered.resetBuffer();
            buffered.setStatus(503);
            buffered.setContentType("application/json");
            buffered.setCharacterEncoding(StandardCharsets.UTF_8.name());
            buffered.getWriter()
                    .write("{\"code\":\"DEPENDENCY_UNAVAILABLE\","
                            + "\"message\":\"Injected eval fault: the refund write outcome is unknown\","
                            + "\"retryable\":true}");
        }
        buffered.copyBodyToResponse();
    }
}
