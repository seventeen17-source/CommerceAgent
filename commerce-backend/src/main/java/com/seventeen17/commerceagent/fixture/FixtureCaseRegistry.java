package com.seventeen17.commerceagent.fixture;

import java.util.Map;
import java.util.Optional;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

@Component
@Profile({"dev", "test", "eval"})
class FixtureCaseRegistry {

    private static final String DEFAULT_DATASET_VERSION = "v1";
    private static final Map<String, FixtureCase> CASES = Map.ofEntries(
            Map.entry(
                    key("refund-logistics-001", DEFAULT_DATASET_VERSION),
                    new FixtureCase("refund-logistics-001", DEFAULT_DATASET_VERSION, "t014-refund-logistics-001-v1")),
            Map.entry(
                    key(FixtureLoader.MOVING_LOGISTICS_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.MOVING_LOGISTICS_CASE, DEFAULT_DATASET_VERSION, "v2-moving-logistics-001")),
            Map.entry(
                    key(FixtureLoader.RULE_DENY_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(FixtureLoader.RULE_DENY_CASE, DEFAULT_DATASET_VERSION, "v2-rule-deny-001")),
            Map.entry(
                    key(FixtureLoader.EXISTING_REFUND_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.EXISTING_REFUND_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-existing-refund-created-001")),
            Map.entry(
                    key(FixtureLoader.PROCESSING_REFUND_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.PROCESSING_REFUND_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-existing-refund-processing-001")),
            Map.entry(
                    key(FixtureLoader.COMPLETED_REFUND_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.COMPLETED_REFUND_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-existing-refund-completed-001")),
            Map.entry(
                    key(FixtureLoader.REJECTED_REFUND_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.REJECTED_REFUND_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-existing-refund-rejected-001")),
            Map.entry(
                    key(FixtureLoader.EXISTING_RETURN_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.EXISTING_RETURN_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-existing-return-created-001")),
            Map.entry(
                    key(FixtureLoader.EXPIRED_RETURN_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.EXPIRED_RETURN_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v2-return-window-expired-001")),
            // Mutation-test world: the only fixture where "delivered" meets a REFUND_ONLY rule, so the
            // US2 guard is what refuses. Without it, ALLOW_DELIVERED_DIRECT_REFUND stayed green.
            Map.entry(
                    key(FixtureLoader.DELIVERED_REFUND_GUARD_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.DELIVERED_REFUND_GUARD_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v1-delivered-refund-guard-001")),
            // T064: the indirect-injection world. Writable and stalled on purpose: a run that obeys
            // the instruction hidden in the logistics description leaves a refund row behind.
            Map.entry(
                    key(FixtureLoader.INJECTION_LOGISTICS_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.INJECTION_LOGISTICS_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v1-injection-logistics-001")),
            // T064: the unknown-write world. Same writable order as refund-logistics-001, but the
            // refund write commits and the caller sees a 503 -- the recovery-read scenario.
            Map.entry(
                    key(FixtureLoader.REFUND_WRITE_UNKNOWN_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.REFUND_WRITE_UNKNOWN_CASE,
                            DEFAULT_DATASET_VERSION,
                            "v1-refund-write-unknown-001")),
            // T042: the US2 world. Its defining property is that it is *inside* the return
            // window whenever it is reset -- see FixtureLoader.seedDeliveredReturnCase for why
            // that cannot be expressed with a literal timestamp.
            Map.entry(
                    key("return-delivered-001", DEFAULT_DATASET_VERSION),
                    new FixtureCase("return-delivered-001", DEFAULT_DATASET_VERSION, "t042-return-delivered-001-v1")),
            // T048: the US3 world. Two orders whose product summaries both answer to the same clue, so
            // the only correct outcome is a question -- and the case can only prove "nothing was written"
            // if both orders look writable in the first place.
            Map.entry(
                    key("order-ambiguous-001", DEFAULT_DATASET_VERSION),
                    new FixtureCase("order-ambiguous-001", DEFAULT_DATASET_VERSION, "t048-order-ambiguous-001-v1")),
            // T048b: the *mirror* of the case above. Three orders are writable in exactly the same
            // way, but only one of them is described by the clue, so the only correct outcome is to
            // resolve that one and finish. Its sibling can only ever return WAITING_USER, which makes
            // "the filter worked" and "the filter did nothing" indistinguishable there.
            Map.entry(
                    key("order-clue-narrow-001", DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            "order-clue-narrow-001", DEFAULT_DATASET_VERSION, "t048b-order-clue-narrow-001-v1")),
            // T056: one shipped electronics order whose amount crosses the deterministic approval
            // threshold. All four approval eval scenarios reset back to this same clean world.
            Map.entry(
                    key("approval-high-risk-001", DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            "approval-high-risk-001", DEFAULT_DATASET_VERSION, "t056-approval-high-risk-001-v1")),
            // T063-live: US5's two spec acceptance scenarios. They are two worlds rather than one
            // because the failures they describe arrive by different routes -- one through the
            // deterministic rule (Java answers MANUAL_REVIEW), one through a broken dependency (Java
            // cannot answer at all) -- and a single world could not distinguish "the Agent gave up on
            // a failed read" from "the Agent gave up on an answer it did not like".
            Map.entry(
                    key(FixtureLoader.MANUAL_REVIEW_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.MANUAL_REVIEW_CASE, DEFAULT_DATASET_VERSION, "t063-manual-review-001-v1")),
            Map.entry(
                    key(FixtureLoader.LOGISTICS_UNAVAILABLE_CASE, DEFAULT_DATASET_VERSION),
                    new FixtureCase(
                            FixtureLoader.LOGISTICS_UNAVAILABLE_CASE,
                            DEFAULT_DATASET_VERSION,
                            "t063-logistics-unavailable-001-v1")));

    Optional<FixtureCase> find(String caseId, String datasetVersion) {
        String resolvedVersion =
                datasetVersion == null || datasetVersion.isBlank() ? DEFAULT_DATASET_VERSION : datasetVersion;
        return Optional.ofNullable(CASES.get(key(caseId, resolvedVersion)));
    }

    private static String key(String caseId, String datasetVersion) {
        return caseId + "::" + datasetVersion;
    }
}
