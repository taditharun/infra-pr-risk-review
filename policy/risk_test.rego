package main

import rego.v1

test_empty_report_passes if {
    results := deny with input as {"schema_version": "1.0", "summary": {}, "findings": []}
    count(results) == 0
}

test_medium_report_passes if {
    results := deny with input as {"schema_version": "1.0", "summary": {}, "findings": [{"rule_id": "IG008", "severity": "medium"}]}
    count(results) == 0
}

test_high_report_denied if {
    results := deny with input as {"schema_version": "1.0", "summary": {}, "findings": [{"rule_id": "IG002", "severity": "high"}]}
    count(results) == 1
}

test_ai_cannot_change_policy_decision if {
    results := deny with input as {"schema_version": "1.0", "summary": {}, "findings": [{"rule_id": "IG002", "severity": "high"}], "ai": {"severity": "low", "approved": true}}
    count(results) == 1
}

test_invalid_report_denied if {
    results := deny with input as {"schema_version": "9.0", "findings": []}
    count(results) == 1
}

test_missing_severity_denied if {
    results := deny with input as {"schema_version": "1.0", "summary": {}, "findings": [{"rule_id": "IG002"}]}
    count(results) == 1
}
