package com.seventeen17.commerceagent.fixture;

import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

/**
 * Applies the configured eval mutation at startup, and only under the {@code test} / {@code eval}
 * profiles.
 *
 * <p>Configuration is a single property ({@code eval.mutation}, default {@code NONE}) rather than a
 * request parameter: a mutation is a property of the server under evaluation, not of the request
 * that happens to arrive next. The class-level {@link Profile} annotation is what keeps production
 * safe — the same reasoning as {@code EvalFaultInjection}.
 *
 * <p>Unknown names are rejected at startup ({@link EvalMutation#fromProperty}) so a typo cannot
 * produce a "mutation run" that silently mutated nothing.
 */
@Component
@Profile({"test", "eval"})
public class EvalMutationSwitch {

    private static final Logger log = LoggerFactory.getLogger(EvalMutationSwitch.class);

    private final EvalMutation mutation;

    public EvalMutationSwitch(@Value("${eval.mutation:NONE}") String configured) {
        this.mutation = EvalMutation.fromProperty(configured);
        EvalMutationState.set(this.mutation);
        // Printed on purpose: a mutation run must be able to prove which mutation it was, and a
        // missing line is the first symptom that the property never reached the server.
        log.warn("Eval mutation is active: {}", this.mutation);
    }

    public EvalMutation mutation() {
        return mutation;
    }

    @PreDestroy
    public void reset() {
        EvalMutationState.clear();
    }
}
