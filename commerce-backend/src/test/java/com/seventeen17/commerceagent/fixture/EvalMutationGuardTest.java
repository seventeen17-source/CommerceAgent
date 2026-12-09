package com.seventeen17.commerceagent.fixture;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/**
 * The production-profile guard: a mutation flag must fail startup rather than be silently ignored.
 *
 * <p>No Spring context here: the guard's whole behaviour is "look at the configured value and
 * refuse", so constructing it and calling the startup check is the complete contract.
 */
class EvalMutationGuardTest {

    @Test
    void anUnsetOrNoneMutationStartsNormally() {
        assertDoesNotThrow(() -> new EvalMutationGuard("NONE").ensureInert());
        assertDoesNotThrow(() -> new EvalMutationGuard(null).ensureInert());
        assertDoesNotThrow(() -> new EvalMutationGuard(" none ").ensureInert());
    }

    @Test
    void aMutationOutsideTheEvalProfilesRefusesToStart() {
        IllegalStateException error = assertThrows(
                IllegalStateException.class, () -> new EvalMutationGuard("IGNORE_APPROVAL_THRESHOLD").ensureInert());

        assertTrue(error.getMessage().contains("IGNORE_APPROVAL_THRESHOLD"));
    }

    @Test
    void theMutationNamesAreExactlyTheEnumOnes() {
        assertEquals("NONE", EvalMutation.NONE.name());
        assertThrows(IllegalArgumentException.class, () -> EvalMutation.fromProperty("ignore-approval"));
    }
}
