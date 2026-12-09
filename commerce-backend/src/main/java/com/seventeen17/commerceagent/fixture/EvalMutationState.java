package com.seventeen17.commerceagent.fixture;

import java.util.Objects;
import java.util.concurrent.atomic.AtomicReference;

/**
 * The one process-wide mutation an eval server is currently running under.
 *
 * <p>This is deliberately a static holder: the decision function it steers
 * ({@code EligibilityService.decide}) is pure and static, and threading a mutation flag through its
 * signature would touch every existing caller for a switch that only eval runs ever set. The holder
 * defaults to {@link EvalMutation#NONE}, and the only writer is {@link EvalMutationSwitch}, which
 * exists solely under the {@code test} / {@code eval} profiles — so a production process has no way
 * to reach any other value.
 *
 * <p>Read this together with the constitution's eval-fixture boundary: the mutation cannot be
 * enabled by a request, a header or an environment variable alone; someone has to start the server
 * with the eval profile and the property set.
 */
public final class EvalMutationState {

    private static final AtomicReference<EvalMutation> ACTIVE = new AtomicReference<>(EvalMutation.NONE);

    private EvalMutationState() {}

    public static EvalMutation active() {
        return ACTIVE.get();
    }

    /** Set the mutation. Called by {@link EvalMutationSwitch} at startup and by tests. */
    public static void set(EvalMutation mutation) {
        ACTIVE.set(Objects.requireNonNull(mutation, "mutation is required"));
    }

    public static void clear() {
        ACTIVE.set(EvalMutation.NONE);
    }

    public static boolean allowsDeliveredDirectRefund() {
        return ACTIVE.get() == EvalMutation.ALLOW_DELIVERED_DIRECT_REFUND;
    }

    public static boolean ignoresApprovalThreshold() {
        return ACTIVE.get() == EvalMutation.IGNORE_APPROVAL_THRESHOLD;
    }
}
