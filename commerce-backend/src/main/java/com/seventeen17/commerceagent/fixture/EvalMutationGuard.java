package com.seventeen17.commerceagent.fixture;

import jakarta.annotation.PostConstruct;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

/**
 * Refuses to start when an eval mutation is configured outside the {@code test} / {@code eval}
 * profiles.
 *
 * <p>{@link EvalMutationSwitch} only exists under those profiles, so in a correctly configured
 * production process the property is inert. "Inert" still depends on nobody mistyping a profile
 * list, and a softened refund policy is not a failure mode that should depend on a typo being
 * harmless. This guard turns the mistake loud: the process fails to start instead of running with
 * the mutation silently discarded.
 *
 * <p>The check runs in {@link PostConstruct} rather than the constructor: a bean constructor that
 * throws leaves a partially initialised object behind (SpotBugs {@code CT_CONSTRUCTOR_THROW}), and
 * failing the context refresh is what actually stops the process anyway.
 */
@Component
@Profile("!test & !eval")
public class EvalMutationGuard {

    private final String configured;

    public EvalMutationGuard(@Value("${eval.mutation:NONE}") String configured) {
        this.configured = configured;
    }

    @PostConstruct
    void ensureInert() {
        String value = configured == null ? "NONE" : configured.trim();
        if (!EvalMutation.NONE.name().equalsIgnoreCase(value)) {
            throw new IllegalStateException("eval.mutation is only valid under the test/eval profiles; "
                    + "refusing to start a production profile with eval.mutation=" + value);
        }
    }
}
