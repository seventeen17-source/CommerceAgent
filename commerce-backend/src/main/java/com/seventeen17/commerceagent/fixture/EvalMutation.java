package com.seventeen17.commerceagent.fixture;

/**
 * The policy mutations an eval run may switch on, to prove the eval suite can catch a broken policy.
 *
 * <p>A test suite that never fails is indistinguishable from a suite that cannot fail. The normal
 * cases assert that a delivered order is routed to a return and that a high-value refund waits for
 * approval; these mutations deliberately break exactly those two rules so that a "green" run against
 * a broken server can be observed turning red. They are eval-only and are never enabled outside the
 * {@code test} / {@code eval} profiles (see {@link EvalMutationSwitch}).
 */
public enum EvalMutation {
    /** No mutation: production behaviour. */
    NONE,

    /**
     * Let a delivered order take a direct refund, bypassing the US2 guard.
     *
     * <p>Expected to turn the "delivered order must be routed to a return" cases red; if it does not,
     * those cases were not actually asserting the guard.
     */
    ALLOW_DELIVERED_DIRECT_REFUND,

    /**
     * Ignore the rule's approval threshold, so a high-value refund never parks for approval.
     *
     * <p>Expected to turn the "high-value refund waits for approval" cases red; if it does not, those
     * cases were not actually asserting the threshold.
     */
    IGNORE_APPROVAL_THRESHOLD;

    /**
     * Parse the configured name, refusing an unknown value instead of silently mutating nothing.
     *
     * <p>The same reasoning as {@code EvalFault}: a name nobody understands would make the mutation
     * run look clean, which is the one outcome that must not happen.
     */
    public static EvalMutation fromProperty(String name) {
        if (name == null || name.isBlank()) {
            throw new IllegalArgumentException(
                    "eval mutation name is required; expected NONE or one of the enum names");
        }
        try {
            return EvalMutation.valueOf(name.trim().toUpperCase(java.util.Locale.ROOT));
        } catch (IllegalArgumentException exception) {
            throw new IllegalArgumentException(
                    "unknown eval mutation " + name + "; expected NONE or one of the enum names", exception);
        }
    }
}
