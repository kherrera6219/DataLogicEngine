package datalogicengine.truthgate

default decision := {"allow": true, "violations": []}

critical_domain if input.risk_domain == "healthcare"
critical_domain if input.risk_domain == "finance"
critical_domain if input.risk_domain == "legal"
critical_domain if input.risk_domain == "safety"
# The governed pipeline (Layer 8) collapses every high-stakes domain to
# "high_risk"; "high" and "critical" are the axis-15 values it maps from.
critical_domain if input.risk_domain == "high_risk"
critical_domain if input.risk_domain == "high"
critical_domain if input.risk_domain == "critical"

confidence_violation := "critical_domain_confidence_below_0_995" if {
  critical_domain
  input.overall_confidence < object.get(input, "minimum_confidence", 0.995)
}

human_review_violation := "human_review_required" if {
  input.axis_17_requires_human
  not input.human_reviewed
}

violations := [v | v := confidence_violation] ++ [v | v := human_review_violation]

decision := {"allow": count(violations) == 0, "violations": violations}
