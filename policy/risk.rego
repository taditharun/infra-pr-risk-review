package main

import rego.v1

valid_report if {
    is_object(input)
    input.schema_version == "1.0"
    is_object(input.summary)
    is_array(input.findings)
    every finding in input.findings {
        is_string(finding.rule_id)
        finding.severity in {"low", "medium", "high", "critical"}
    }
}

deny contains "A valid version 1.0 deterministic report is required." if {
    not valid_report
}

deny contains message if {
    valid_report
    some finding in input.findings
    finding.severity in {"high", "critical"}
    message := sprintf("%s requires human review under the high-severity policy.", [finding.rule_id])
}
