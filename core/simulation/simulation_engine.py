"""
Simulation Engine

This module provides the simulation capabilities for the UKG system,
including expert persona simulation and knowledge refinement.
"""

import logging
import uuid
from datetime import datetime


class SimulationEngine:
    """
    Simulation Engine

    This component manages the simulation capabilities of the UKG system,
    including expert role simulation, knowledge refinement, and
    confidence assessment.
    """

    def __init__(
        self, config=None, graph_manager=None, memory_manager=None, ka_engine=None
    ):
        """
        Initialize the Simulation Engine.

        Args:
            config (dict, optional): Configuration dictionary
            graph_manager: Graph Manager instance
            memory_manager: Memory Manager instance
            ka_engine: Knowledge Algorithm Engine instance
        """
        logging.info(f"[{datetime.now()}] Initializing SimulationEngine...")
        self.config = config or {}
        self.graph_manager = graph_manager
        self.memory_manager = memory_manager
        self.ka_engine = ka_engine

        # Configuration
        self.sim_config = self.config.get("simulation", {})
        self.max_passes = self.sim_config.get("max_simulation_passes", 3)
        self.target_confidence = self.sim_config.get("target_confidence_overall", 0.90)

        # Phase 2 Infrastructure
        try:
            from backend.knowledge_algorithm.axis_mapper import (
                AxisMapper,  # inversion:ok — lazy optional Phase 2 infrastructure
            )
            from backend.knowledge_algorithm.truth_engine import (
                TruthEngine,  # inversion:ok
            )
            from backend.knowledge_algorithm.workflow_loader import (
                WorkflowLoader,  # inversion:ok
            )

            self.axis_mapper = AxisMapper()
            self.truth_engine = TruthEngine()
            self.workflow_loader = WorkflowLoader()
            logging.info(
                f"[{datetime.now()}] Phase 2 Infrastructure (AxisMapper, TruthEngine, WorkflowLoader) initialized."
            )
        except Exception as e:
            logging.error(
                f"[{datetime.now()}] Failed to initialize Phase 2 Infrastructure: {e!s}"
            )
            self.axis_mapper = None
            self.truth_engine = None
            self.workflow_loader = None

        # Initialize all simulation layers (4-10)
        self._initialize_simulation_layers()

        # Persona configuration
        self.personas = {
            "knowledge": {
                "enabled": True,
                "weight": 1.0,
                "components": [
                    "job_role",
                    "education",
                    "certifications",
                    "skills",
                    "training",
                    "career_path",
                    "related_jobs",
                ],
            },
            "sector": {
                "enabled": True,
                "weight": 1.0,
                "components": [
                    "job_role",
                    "education",
                    "certifications",
                    "skills",
                    "training",
                    "career_path",
                    "related_jobs",
                ],
            },
            "regulatory": {
                "enabled": True,
                "weight": 1.0,
                "components": [
                    "job_role",
                    "education",
                    "certifications",
                    "skills",
                    "training",
                    "career_path",
                    "related_jobs",
                ],
            },
            "compliance": {
                "enabled": True,
                "weight": 1.0,
                "components": [
                    "job_role",
                    "education",
                    "certifications",
                    "skills",
                    "training",
                    "career_path",
                    "related_jobs",
                ],
            },
        }

        # Override with config if provided
        personas_config = self.sim_config.get("personas")
        if personas_config:
            for persona_id, persona_config in personas_config.items():
                if persona_id in self.personas:
                    self.personas[persona_id].update(persona_config)

        # Active simulations
        self.active_simulations = {}

        # Layer configuration
        self.layer_config = self.sim_config.get("layers", {})
        self.pov_engine_enabled = self.layer_config.get("pov_engine_enabled", True)
        self.integration_engine_enabled = self.layer_config.get(
            "integration_engine_enabled", True
        )
        self.agi_simulation_enabled = self.layer_config.get(
            "agi_simulation_enabled", True
        )

        # Layers 5 and 7 are initialized by _initialize_simulation_layers()
        # above (canonical layer5_integration.Layer5IntegrationEngine and
        # layer7_agi_system.AGISimulationEngine). A previously duplicated block
        # here re-imported the *legacy* layer5_legacy_integration engine and
        # overwrote the canonical Layer 5 — removed (A6a). The execution guards
        # at run time check `not self.layer5_engine` / `not self.layer7_engine`,
        # so a failed import still skips the layer safely.

        # Stats
        self.stats = {
            "simulations_started": 0,
            "simulations_completed": 0,
            "passes_executed": 0,
            "average_confidence": 0.0,
            "sekre_analyses": 0,
        }

        # Layer 10 meta-cognition: Self-Evolving Knowledge Refinement Engine.
        # Analyzes completed simulations post-L10 to surface knowledge-improvement
        # suggestions. Fail-safe and read-only by default (auto_improve gates any
        # write-back, and is off unless explicitly enabled in config['sekre']).
        self.sekre_enabled = self.sim_config.get("enable_sekre", True)
        self.sekre_engine = None
        if self.sekre_enabled:
            try:
                from core.self_evolving.sekre_engine import SekreEngine

                self.sekre_engine = SekreEngine(
                    config=self.config,
                    graph_manager=self.graph_manager,
                    memory_manager=self.memory_manager,
                )
                logging.info(
                    f"[{datetime.now()}] SEKRE post-L10 analysis engine initialized"
                )
            except Exception as e:
                logging.warning(f"[{datetime.now()}] SEKRE engine unavailable: {e}")
                self.sekre_enabled = False

        logging.info(f"[{datetime.now()}] SimulationEngine initialized")

    def _initialize_simulation_layers(self):
        """Initialize all simulation layer engines (Layers 4-10)."""
        layer_config = self.sim_config.get("layers", {})

        # Layer 4: Reasoning & Logic Engine
        self.layer4_enabled = layer_config.get("enable_layer4_reasoning", True)
        self.layer4_engine = None
        if self.layer4_enabled:
            try:
                from core.simulation.layer4_reasoning import Layer4ReasoningEngine

                self.layer4_engine = Layer4ReasoningEngine(
                    config=self.config.get("layer4", {})
                )
                logging.info(f"[{datetime.now()}] Layer 4 Reasoning Engine initialized")
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 4 Reasoning Engine: {e!s}"
                )
                self.layer4_enabled = False

        # Layer 5: Memory & Analysis Integration
        self.layer5_enabled = layer_config.get("enable_layer5_integration", True)
        self.layer5_engine = None
        if self.layer5_enabled:
            try:
                from core.simulation.layer5_integration import Layer5IntegrationEngine

                self.layer5_engine = Layer5IntegrationEngine(
                    config=self.config.get("layer5", {}),
                    system_manager=None,  # Will be set later by united_system_manager
                )
                logging.info(
                    f"[{datetime.now()}] Layer 5 Integration Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 5 Integration Engine: {e!s}"
                )
                self.layer5_enabled = False

        # Layer 6: Knowledge Enhancement
        self.layer6_enabled = layer_config.get("enable_layer6_enhancement", True)
        self.layer6_engine = None
        if self.layer6_enabled:
            try:
                from core.simulation.layer6_enhancement import Layer6EnhancementEngine

                self.layer6_engine = Layer6EnhancementEngine(
                    config=self.config.get("layer6", {})
                )
                logging.info(
                    f"[{datetime.now()}] Layer 6 Enhancement Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 6 Enhancement Engine: {e!s}"
                )
                self.layer6_enabled = False

        # Layer 7: AGI Simulation
        self.layer7_enabled = layer_config.get("enable_layer7_agi", True)
        self.layer7_engine = None
        if self.layer7_enabled:
            try:
                from core.simulation.layer7_agi_system import AGISimulationEngine

                self.layer7_engine = AGISimulationEngine(
                    config=self.config.get("layer7", {}),
                    system_manager=None,  # Will be set later by united_system_manager
                )
                logging.info(
                    f"[{datetime.now()}] Layer 7 AGI Simulation Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 7 AGI Simulation Engine: {e!s}"
                )
                self.layer7_enabled = False

        # Layer 8: Quantum Simulation
        self.layer8_enabled = layer_config.get("enable_layer8_quantum", True)
        self.layer8_engine = None
        if self.layer8_enabled:
            try:
                from core.simulation.layer8_quantum import Layer8QuantumEngine

                self.layer8_engine = Layer8QuantumEngine(
                    config=self.config.get("layer8", {})
                )
                logging.info(
                    f"[{datetime.now()}] Layer 8 Quantum Simulation Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 8 Quantum Engine: {e!s}"
                )
                self.layer8_enabled = False

        # Layer 9: Recursive Processing
        self.layer9_enabled = layer_config.get("enable_layer9_recursive", True)
        self.layer9_engine = None
        if self.layer9_enabled:
            try:
                from core.simulation.layer9_recursive import Layer9RecursiveEngine

                self.layer9_engine = Layer9RecursiveEngine(
                    config=self.config.get("layer9", {})
                )
                logging.info(
                    f"[{datetime.now()}] Layer 9 Recursive Processing Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 9 Recursive Engine: {e!s}"
                )
                self.layer9_enabled = False

        # Layer 10: Final Synthesis
        self.layer10_enabled = layer_config.get("enable_layer10_synthesis", True)
        self.layer10_engine = None
        if self.layer10_enabled:
            try:
                from core.simulation.layer10_synthesis import Layer10SynthesisEngine

                self.layer10_engine = Layer10SynthesisEngine(
                    config=self.config.get("layer10", {})
                )
                logging.info(
                    f"[{datetime.now()}] Layer 10 Final Synthesis Engine initialized"
                )
            except Exception as e:
                logging.error(
                    f"[{datetime.now()}] Failed to initialize Layer 10 Synthesis Engine: {e!s}"
                )
                self.layer10_enabled = False

    def start_simulation(
        self,
        query: str,
        context: dict | None = None,
        session_id: str | None = None,
        simulation_params: dict | None = None,
    ) -> dict:
        """
        Start a new simulation.

        Args:
            query: User query or input
            context: Optional context information
            session_id: Optional session ID
            simulation_params: Optional simulation parameters

        Returns:
            dict: Simulation record
        """
        # Generate simulation ID
        sim_id = f"SIM_{str(uuid.uuid4())[:8]}_{int(datetime.now().timestamp())}"
        start_time = datetime.now()

        # Prepare simulation parameters
        params = {
            "max_passes": self.max_passes,
            "target_confidence": self.target_confidence,
            "personas": self.personas.copy(),
        }

        # Update with custom parameters if provided
        if simulation_params:
            if "max_passes" in simulation_params:
                params["max_passes"] = simulation_params["max_passes"]
            if "target_confidence" in simulation_params:
                params["target_confidence"] = simulation_params["target_confidence"]
            if "personas" in simulation_params:
                for persona_id, persona_config in simulation_params["personas"].items():
                    if persona_id in params["personas"]:
                        params["personas"][persona_id].update(persona_config)

        # Create simulation record
        simulation = {
            "simulation_id": sim_id,
            "session_id": session_id,
            "query": query,
            "context": context or {},
            "params": params,
            "status": "started",
            "start_time": start_time.isoformat(),
            "end_time": None,
            "duration_ms": None,
            "passes": [],
            "current_pass": 0,
            "results": None,
            "confidence": {
                "overall": 0.0,
                "knowledge": 0.0,
                "sector": 0.0,
                "regulatory": 0.0,
                "compliance": 0.0,
            },
            "error": None,
        }

        # Add to active simulations
        self.active_simulations[sim_id] = simulation

        # Update stats
        self.stats["simulations_started"] += 1

        logging.info(f"[{datetime.now()}] Started simulation {sim_id}")

        return simulation

    def get_simulation(self, simulation_id: str) -> dict | None:
        """
        Get a simulation by ID.

        Args:
            simulation_id: Simulation ID

        Returns:
            dict: Simulation record or None if not found
        """
        return self.active_simulations.get(simulation_id)

    def _apply_layer5_integration(self, context: dict, simulation_id: str) -> dict:
        """
        Apply Layer 5 Integration Engine processing to a simulation context.

        Args:
            simulation_id: ID of the simulation
            context: Simulation context with results from Layers 1-4

        Returns:
            dict: Enhanced context with Layer 5 integration
        """
        # Skip if Layer 5 is not enabled
        if not self.integration_engine_enabled or not self.layer5_engine:
            logging.info(
                f"[{datetime.now()}] Layer 5 integration skipped for {simulation_id}"
            )
            return context

        # Get simulation details
        simulation = self.active_simulations.get(simulation_id)
        if not simulation:
            logging.warning(
                f"[{datetime.now()}] Cannot apply Layer 5 integration - simulation {simulation_id} not found"
            )
            return context

        # Check for gatekeeper decision
        _current_pass = simulation.get("current_pass", 1)  # For future use
        gatekeeper_decision = context.get("gatekeeper_decision", {})
        layer5_activation = gatekeeper_decision.get("layer_activations", {}).get(
            "layer_5", {}
        )

        # Skip if gatekeeper says no activation needed
        if not layer5_activation.get("activate", False):
            logging.info(
                f"[{datetime.now()}] Layer 5 integration not activated by gatekeeper for {simulation_id}"
            )
            return context

        try:
            # Get Layer 5 parameters from gatekeeper if available
            layer5_params = None
            if "gatekeeper" in context and hasattr(
                context["gatekeeper"], "get_layer5_integration_parameters"
            ):
                gatekeeper = context["gatekeeper"]
                layer5_params = gatekeeper.get_layer5_integration_parameters(context)

            # Process through Layer 5 Integration Engine
            logging.info(
                f"[{datetime.now()}] Processing simulation {simulation_id} through Layer 5 Integration Engine"
            )
            start_time = datetime.now()

            integrated_context = self.layer5_engine.process(context, layer5_params)

            # Track performance
            processing_time = (datetime.now() - start_time).total_seconds()
            logging.info(
                f"[{datetime.now()}] Layer 5 integration complete for {simulation_id} in {processing_time:.2f}s"
            )

            # Update metrics
            confidence_before = context.get("confidence_score", 0.0)
            confidence_after = integrated_context.get(
                "confidence_score", confidence_before
            )
            confidence_delta = max(0, confidence_after - confidence_before)

            # Log improvement
            if confidence_delta > 0:
                logging.info(
                    f"[{datetime.now()}] Layer 5 improved confidence for {simulation_id} by {confidence_delta:.4f}"
                )

            return integrated_context

        except Exception as e:
            logging.error(
                f"[{datetime.now()}] Layer 5 integration error for {simulation_id}: {e!s}"
            )
            # Return original context on error
            return context

    def _apply_layer7_agi_processing(self, context: dict, simulation_id: str) -> dict:
        """
        Apply Layer 7 AGI Simulation Engine processing to the context.

        Args:
            context: Simulation context to process
            simulation_id: Simulation ID

        Returns:
            dict: Updated context with Layer 7 AGI simulation applied
        """
        # Skip if Layer 7 is not enabled
        if not self.agi_simulation_enabled or not self.layer7_engine:
            logging.info(
                f"[{datetime.now()}] Layer 7 AGI simulation skipped for {simulation_id}"
            )
            return context

        # Get simulation details
        simulation = self.active_simulations.get(simulation_id)
        if not simulation:
            logging.warning(
                f"[{datetime.now()}] Cannot apply Layer 7 AGI simulation - simulation {simulation_id} not found"
            )
            return context

        # Check for gatekeeper decision
        _current_pass = simulation.get("current_pass", 1)  # For future use
        gatekeeper_decision = context.get("gatekeeper_decision", {})
        layer7_activation = gatekeeper_decision.get("layer_activations", {}).get(
            "layer_7", {}
        )

        # Skip if gatekeeper says no activation needed
        if not layer7_activation.get("activate", False):
            logging.info(
                f"[{datetime.now()}] Layer 7 AGI simulation not activated by gatekeeper for {simulation_id}"
            )
            return context

        try:
            # Get Layer 7 parameters from gatekeeper if available
            _layer7_params = None  # For future use
            pov_engine = None

            if "gatekeeper" in context and hasattr(
                context["gatekeeper"], "get_layer7_agi_parameters"
            ):
                gatekeeper = context["gatekeeper"]
                _layer7_params = gatekeeper.get_layer7_agi_parameters(context)

            # Get POV Engine if available for context expansion
            if "pov_engine" in context:
                pov_engine = context["pov_engine"]

            # Add historical confidence for tracking decay
            if simulation.get("passes"):
                historical_confidence = [
                    p.get("confidence", {}).get("overall", 0.0)
                    for p in simulation["passes"]
                ]
                context["historical_confidence"] = historical_confidence

            # Process through Layer 7 AGI Simulation Engine
            logging.info(
                f"[{datetime.now()}] Processing simulation {simulation_id} through Layer 7 AGI Simulation Engine"
            )
            start_time = datetime.now()

            # Process through AGI Simulation Engine
            agi_context = self.layer7_engine.process(context, pov_engine)

            # Track performance
            processing_time = (datetime.now() - start_time).total_seconds()
            logging.info(
                f"[{datetime.now()}] Layer 7 AGI simulation complete for {simulation_id} in {processing_time:.2f}s"
            )

            # Update metrics
            confidence_before = context.get("confidence_score", 0.0)
            confidence_after = agi_context.get("confidence_score", confidence_before)
            confidence_delta = (
                confidence_after - confidence_before
            )  # Can be negative with AGI

            # Track entropy
            entropy = agi_context.get("entropy", 0.0)

            # Log results
            if confidence_delta > 0:
                logging.info(
                    f"[{datetime.now()}] Layer 7 improved confidence for {simulation_id} by {confidence_delta:.4f}"
                )
            elif confidence_delta < 0:
                logging.info(
                    f"[{datetime.now()}] Layer 7 reduced confidence for {simulation_id} by {abs(confidence_delta):.4f}"
                )

            logging.info(
                f"[{datetime.now()}] Layer 7 entropy for {simulation_id}: {entropy:.4f}"
            )

            # Check for Layer 8 escalation
            if agi_context.get("layer8_escalation"):
                logging.info(
                    f"[{datetime.now()}] Layer 7 escalated simulation {simulation_id} to Layer 8"
                )

            # Update the context with AGI processing metadata
            agi_context["layer7_applied"] = True
            agi_context["layer7_processing_details"] = {
                "entropy": entropy,
                "confidence_delta": confidence_delta,
                "emergence_score": agi_context.get("emergence_score", 0.0),
                "processing_time_seconds": processing_time,
                "escalated_to_layer8": bool(agi_context.get("layer8_escalation")),
            }

            return agi_context

        except Exception as e:
            logging.error(
                f"[{datetime.now()}] Layer 7 AGI simulation error for {simulation_id}: {e!s}"
            )
            # Return original context on error
            context["layer7_error"] = str(e)
            return context

    def _process_simulation_layers(
        self, context: dict, simulation_id: str, current_pass: int
    ) -> dict:
        """
        Process context through all simulation layers (4-10) in sequence.

        Args:
            context: Simulation context
            simulation_id: Simulation ID
            current_pass: Current simulation pass number

        Returns:
            Enhanced context after processing through all layers
        """
        logging.info(
            f"[{datetime.now()}] Processing simulation layers 4-10 for {simulation_id}, pass {current_pass}"
        )

        enhanced_context = context.copy()

        # Layer 4: Reasoning & Logic Engine
        if self.layer4_enabled and self.layer4_engine:
            try:
                logging.info(
                    f"[{datetime.now()}] Applying Layer 4: Reasoning & Logic Engine"
                )
                enhanced_context = self.layer4_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 4 processing error: {e!s}")
                enhanced_context["layer4_error"] = str(e)

        # Layer 5: Memory & Analysis Integration
        if self.layer5_enabled and self.layer5_engine:
            try:
                logging.info(
                    f"[{datetime.now()}] Applying Layer 5: Memory & Analysis Integration"
                )
                enhanced_context = self.layer5_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 5 processing error: {e!s}")
                enhanced_context["layer5_error"] = str(e)

        # Layer 6: Knowledge Enhancement
        if self.layer6_enabled and self.layer6_engine:
            try:
                logging.info(
                    f"[{datetime.now()}] Applying Layer 6: Knowledge Enhancement"
                )
                enhanced_context = self.layer6_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 6 processing error: {e!s}")
                enhanced_context["layer6_error"] = str(e)

        # Layer 7: AGI Simulation
        if self.layer7_enabled and self.layer7_engine:
            try:
                logging.info(f"[{datetime.now()}] Applying Layer 7: AGI Simulation")
                pov_engine = enhanced_context.get("pov_engine", None)
                enhanced_context = self.layer7_engine.process(
                    enhanced_context, pov_engine
                )
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 7 processing error: {e!s}")
                enhanced_context["layer7_error"] = str(e)

        # Layer 8: Quantum Simulation
        if self.layer8_enabled and self.layer8_engine:
            try:
                logging.info(f"[{datetime.now()}] Applying Layer 8: Quantum Simulation")
                enhanced_context = self.layer8_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 8 processing error: {e!s}")
                enhanced_context["layer8_error"] = str(e)

        # Layer 9: Recursive Processing
        if self.layer9_enabled and self.layer9_engine:
            try:
                logging.info(
                    f"[{datetime.now()}] Applying Layer 9: Recursive Processing"
                )
                enhanced_context = self.layer9_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 9 processing error: {e!s}")
                enhanced_context["layer9_error"] = str(e)

        # Layer 10: Final Synthesis
        if self.layer10_enabled and self.layer10_engine:
            try:
                logging.info(f"[{datetime.now()}] Applying Layer 10: Final Synthesis")
                enhanced_context = self.layer10_engine.process(enhanced_context)
            except Exception as e:
                logging.error(f"[{datetime.now()}] Layer 10 processing error: {e!s}")
                enhanced_context["layer10_error"] = str(e)

        logging.info(
            f"[{datetime.now()}] Completed processing all simulation layers for {simulation_id}"
        )
        return enhanced_context

    def run_simulation_pass(self, simulation_id: str) -> dict:
        """
        Run a single pass of the simulation.

        Args:
            simulation_id: Simulation ID

        Returns:
            dict: Updated simulation record
        """
        # Get simulation
        simulation = self.get_simulation(simulation_id)
        if not simulation:
            return {"error": f"Simulation with ID {simulation_id} not found"}

        # Check if simulation is already completed
        if simulation["status"] in ("completed", "failed", "cancelled"):
            return simulation

        # Increment pass counter
        current_pass = simulation["current_pass"] + 1
        simulation["current_pass"] = current_pass

        # Create pass record
        pass_record = {
            "pass_number": current_pass,
            "start_time": datetime.now().isoformat(),
            "end_time": None,
            "duration_ms": None,
            "persona_results": {},
            "confidence": {
                "overall": 0.0,
                "knowledge": 0.0,
                "sector": 0.0,
                "regulatory": 0.0,
                "compliance": 0.0,
            },
            "synthesis": None,
            "status": "started",
        }

        try:
            # Record start time for duration calculation
            pass_start_time = datetime.now()

            # Execute Workflow Steps (1-12)
            steps = self.workflow_loader.steps if self.workflow_loader else []
            for step in steps:
                step_num = step["step_number"]
                step_data = step["data"]

                logging.info(
                    f"[{datetime.now()}] Pass {current_pass} | Step {step_num}: {step_data.get('name')}"
                )

                if step_num == 1 and current_pass == 1:
                    # Step 1: Complexity Routing
                    self._run_routing_step(simulation, pass_record)
                elif step_num == 2:
                    # Step 2: Axis Mapping
                    self._run_mapping_step(simulation, pass_record)
                elif step_num == 3:
                    # Step 3: Quad Persona Simulation
                    self._run_persona_step(
                        simulation, pass_record, simulation_id, current_pass
                    )
                elif 4 <= step_num <= 10:
                    # Steps 4-10: Reasoning & Synthesis Pipeline
                    self._run_pipeline_step(simulation, pass_record, step_num)
                elif step_num == 11:
                    # Step 11: Truth & Validation
                    self._run_validation_step(simulation, pass_record)

            # Calculate overall confidence
            overall_confidence = self._calculate_overall_confidence(
                pass_record["confidence"]
            )
            pass_record["confidence"]["overall"] = overall_confidence

            # Synthesize results
            synthesis = self._synthesize_results(
                pass_record["persona_results"],
                simulation["query"],
                simulation["context"],
                current_pass,
            )

            # Create context object for gatekeeper and Layer 5
            context = {
                "simulation_id": simulation_id,
                "simulation_pass": current_pass,
                "query": simulation["query"],
                "context": simulation["context"],
                "persona_results": pass_record["persona_results"],
                "synthesis": synthesis,
                "confidence_score": overall_confidence,
                "confidence": pass_record["confidence"],
                "uncertainty_level": max(0.0, 1.0 - overall_confidence),
                "entropy_score": 0.0,  # Will be calculated in future implementation
            }

            # Create or use existing Gatekeeper Agent
            from core.simulation.gatekeeper_agent import GatekeeperAgent

            gatekeeper = GatekeeperAgent()

            # Pass through Gatekeeper to determine layer activation
            gatekeeper_decision = gatekeeper.evaluate(context)
            context["gatekeeper_decision"] = gatekeeper_decision
            context["gatekeeper"] = gatekeeper

            # Apply simulation layers 4-10 in sequence
            context = self._process_simulation_layers(
                context, simulation_id, current_pass
            )

            # Update synthesis and confidence from layer processing
            if "final_output" in context:
                synthesis["content"] = context["final_output"].get(
                    "content", synthesis["content"]
                )
                final_confidence = context.get("final_confidence", overall_confidence)
                if final_confidence > overall_confidence:
                    overall_confidence = final_confidence
                    pass_record["confidence"]["overall"] = overall_confidence

            pass_record["synthesis"] = synthesis

            # Calculate duration
            pass_end_time = datetime.now()
            duration_ms = (pass_end_time - pass_start_time).total_seconds() * 1000
            pass_record["duration_ms"] = duration_ms
            pass_record["end_time"] = pass_end_time.isoformat()

            # Update pass status
            pass_record["status"] = "completed"

            # Add pass to simulation
            simulation["passes"].append(pass_record)

            # Update simulation confidence
            simulation["confidence"] = pass_record["confidence"].copy()

            # Check if we've reached target confidence
            if overall_confidence >= simulation["params"]["target_confidence"]:
                simulation["status"] = "completed"
                simulation["end_time"] = datetime.now().isoformat()
                simulation["duration_ms"] = (
                    datetime.fromisoformat(simulation["end_time"])
                    - datetime.fromisoformat(simulation["start_time"])
                ).total_seconds() * 1000
                simulation["results"] = synthesis

                # Update stats
                self.stats["simulations_completed"] += 1
                self.stats["passes_executed"] += current_pass

                # Update average confidence
                total_confidence = self.stats["average_confidence"] * (
                    self.stats["simulations_completed"] - 1
                )
                self.stats["average_confidence"] = (
                    total_confidence + overall_confidence
                ) / self.stats["simulations_completed"]

                logging.info(
                    f"[{datetime.now()}] Simulation {simulation_id} completed with confidence {overall_confidence:.2f}"
                )

            # Check if we've reached max passes
            elif current_pass >= simulation["params"]["max_passes"]:
                simulation["status"] = "completed"
                simulation["end_time"] = datetime.now().isoformat()
                simulation["duration_ms"] = (
                    datetime.fromisoformat(simulation["end_time"])
                    - datetime.fromisoformat(simulation["start_time"])
                ).total_seconds() * 1000
                simulation["results"] = synthesis

                # Update stats
                self.stats["simulations_completed"] += 1
                self.stats["passes_executed"] += current_pass

                # Update average confidence
                total_confidence = self.stats["average_confidence"] * (
                    self.stats["simulations_completed"] - 1
                )
                self.stats["average_confidence"] = (
                    total_confidence + overall_confidence
                ) / self.stats["simulations_completed"]

                logging.info(
                    f"[{datetime.now()}] Simulation {simulation_id} completed with max passes reached"
                )

        except Exception as e:
            # Record error
            pass_record["status"] = "failed"
            pass_record["end_time"] = datetime.now().isoformat()

            if pass_start_time:
                pass_record["duration_ms"] = (
                    datetime.fromisoformat(pass_record["end_time"]) - pass_start_time
                ).total_seconds() * 1000

            # Add pass to simulation
            simulation["passes"].append(pass_record)

            # Update simulation status
            simulation["status"] = "failed"
            simulation["end_time"] = datetime.now().isoformat()
            simulation["error"] = str(e)

            if simulation["start_time"]:
                simulation["duration_ms"] = (
                    datetime.fromisoformat(simulation["end_time"])
                    - datetime.fromisoformat(simulation["start_time"])
                ).total_seconds() * 1000

            logging.error(
                f"[{datetime.now()}] Error in simulation {simulation_id}: {e!s}"
            )

        return simulation

    def _run_persona_simulation(
        self,
        persona_id: str,
        query: str,
        context: dict,
        simulation_id: str,
        pass_number: int,
    ) -> dict:
        """
        Run simulation for a specific persona.

        Args:
            persona_id: Persona ID
            query: User query
            context: Context information
            simulation_id: Simulation ID
            pass_number: Current pass number

        Returns:
            dict: Persona simulation results
        """
        # Create persona result record
        result = {
            "persona_id": persona_id,
            "simulation_id": simulation_id,
            "pass_number": pass_number,
            "start_time": datetime.now().isoformat(),
            "end_time": None,
            "duration_ms": None,
            "components": {},
            "response": None,
            "confidence": 0.0,
            "status": "started",
        }

        try:
            start_time = datetime.now()

            # Get persona configuration
            simulation = self.active_simulations[simulation_id]
            persona_config = simulation["params"]["personas"][persona_id]

            # Process each component
            component_confidences = []
            for component_id in persona_config["components"]:
                # Run component simulation
                component_result = self._run_component_simulation(
                    persona_id=persona_id,
                    component_id=component_id,
                    query=query,
                    context=context,
                    simulation_id=simulation_id,
                    pass_number=pass_number,
                )

                # Add to result
                result["components"][component_id] = component_result

                # Add confidence to list for averaging
                component_confidences.append(component_result.get("confidence", 0.0))

            # Calculate overall persona confidence
            if component_confidences:
                result["confidence"] = sum(component_confidences) / len(
                    component_confidences
                )

            # Generate response by combining components
            response = self._generate_persona_response(
                persona_id=persona_id,
                components=result["components"],
                query=query,
                context=context,
            )

            result["response"] = response

            # Calculate duration
            end_time = datetime.now()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            result["duration_ms"] = duration_ms
            result["end_time"] = end_time.isoformat()

            # Update status
            result["status"] = "completed"

        except Exception as e:
            # Record error
            result["status"] = "failed"
            result["end_time"] = datetime.now().isoformat()
            result["error"] = str(e)

            if "start_time" in locals():
                result["duration_ms"] = (
                    datetime.fromisoformat(result["end_time"]) - start_time
                ).total_seconds() * 1000

            logging.error(
                f"[{datetime.now()}] Error in persona simulation {persona_id}: {e!s}"
            )

        return result

    def _run_component_simulation(
        self,
        persona_id: str,
        component_id: str,
        query: str,
        context: dict,
        simulation_id: str,
        pass_number: int,
    ) -> dict:
        """
        Run simulation for a specific persona component.

        Args:
            persona_id: Persona ID
            component_id: Component ID
            query: User query
            context: Context information
            simulation_id: Simulation ID
            pass_number: Current pass number

        Returns:
            dict: Component simulation results
        """
        # Create component result record
        result = {
            "persona_id": persona_id,
            "component_id": component_id,
            "simulation_id": simulation_id,
            "pass_number": pass_number,
            "start_time": datetime.now().isoformat(),
            "end_time": None,
            "duration_ms": None,
            "response": None,
            "confidence": 0.0,
            "status": "started",
        }

        try:
            start_time = datetime.now()

            # Prepare KA execution parameters
            ka_params = {
                "persona_id": persona_id,
                "component_id": component_id,
                "query": query,
                "context": context,
                "axis_vector": context.get("axis_vector", {}),
                "simulation_id": simulation_id,
                "pass_number": pass_number,
            }

            if not self.ka_engine:
                raise RuntimeError(
                    "Canonical KA engine is required for persona simulation"
                )

            ka_id = "KA-012"
            execution = self.ka_engine.execute_typed(
                ka_id,
                {
                    "query": query,
                    "active_personas": [persona_id],
                    "context": {
                        **context,
                        "component_id": component_id,
                        "axis_vector": context.get("axis_vector", {}),
                        "pass_number": pass_number,
                    },
                },
                session_id=simulation_id,
            )
            ka_results = execution.require_output()
            persona_results = ka_results.get("persona_results")
            if not isinstance(persona_results, list) or not persona_results:
                raise RuntimeError("KA-012 output is missing persona_results")
            persona_result = persona_results[0]
            measured_confidence = persona_result.get("confidence")
            result["ka_id"] = ka_id
            result["response"] = persona_result.get("response")
            result["confidence"] = (
                float(measured_confidence)
                if isinstance(measured_confidence, (int, float))
                else 0.0
            )
            result["ka_execution_id"] = execution.trace_id

            # Calculate duration
            end_time = datetime.now()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            result["duration_ms"] = duration_ms
            result["end_time"] = end_time.isoformat()

            # Update status
            result["status"] = "completed"

        except Exception as e:
            # Record error
            result["status"] = "failed"
            result["end_time"] = datetime.now().isoformat()
            result["error"] = str(e)

            if "start_time" in locals():
                result["duration_ms"] = (
                    datetime.fromisoformat(result["end_time"]) - start_time
                ).total_seconds() * 1000

            logging.error(
                f"[{datetime.now()}] Error in component simulation {persona_id}/{component_id}: {e!s}"
            )

        return result

    def _generate_persona_response(
        self, persona_id: str, components: dict, query: str, context: dict
    ) -> dict:
        """
        Generate a combined response for a persona from its components.

        Args:
            persona_id: Persona ID
            components: Component results
            query: User query
            context: Context information

        Returns:
            dict: Combined response
        """
        # Basic combination - could be enhanced with more sophisticated approach
        combined_response = {
            "persona_id": persona_id,
            "perspective": f"{persona_id.capitalize()} Expert",
            "content": "",
        }

        # Get component responses
        component_contents = []
        for component_id, component in components.items():
            if component.get("status") == "completed" and component.get("response"):
                response_content = component["response"].get("content", "")
                if response_content:
                    component_contents.append(
                        f"[{component_id.capitalize()}] {response_content}"
                    )

        # Combine content
        if component_contents:
            combined_response["content"] = "\n\n".join(component_contents)
        else:
            combined_response["content"] = (
                f"No {persona_id.capitalize()} Expert response available."
            )

        return combined_response

    def _generate_fallback_response(
        self, persona_id: str, component_id: str, query: str
    ) -> dict:
        """
        Generate a fallback response when KA execution fails.

        Args:
            persona_id: Persona ID
            component_id: Component ID
            query: User query

        Returns:
            dict: Fallback response
        """
        fallback_responses = {
            "knowledge": {
                "job_role": {
                    "content": "As a Knowledge Expert, I would approach this from the perspective of maintaining comprehensive understanding of the subject domain."
                },
                "education": {
                    "content": "Education in knowledge management and information science would suggest organizing this information systematically."
                },
            },
            "sector": {
                "job_role": {
                    "content": "From a sector expertise perspective, industry standards and current market trends would inform this analysis."
                },
                "education": {
                    "content": "Sector-specific education emphasizes practical applications and industry-specific knowledge frameworks."
                },
            },
            "regulatory": {
                "job_role": {
                    "content": "As a Regulatory Expert, compliance with relevant standards and regulations is essential in this context."
                },
                "education": {
                    "content": "Regulatory education focuses on understanding legislative frameworks and their practical implications."
                },
            },
            "compliance": {
                "job_role": {
                    "content": "From a compliance perspective, ensuring adherence to policies while maintaining operational efficiency is key."
                },
                "education": {
                    "content": "Compliance education emphasizes risk management and governance frameworks applicable to this situation."
                },
            },
        }

        # Get fallback response if available
        if (
            persona_id in fallback_responses
            and component_id in fallback_responses[persona_id]
        ):
            response = fallback_responses[persona_id][component_id].copy()
        else:
            # Generic fallback
            response = {
                "content": f"From the {persona_id.capitalize()} {component_id.capitalize()} perspective, a structured analysis would help address this query."
            }

        # Add metadata
        response["persona_id"] = persona_id
        response["component_id"] = component_id
        response["is_fallback"] = True

        return response

    def _calculate_overall_confidence(self, confidences: dict) -> float:
        """
        Calculate overall confidence from individual confidence scores.

        Args:
            confidences: Dictionary of confidence scores

        Returns:
            float: Overall confidence score
        """
        # Exclude 'overall' key if present
        relevant_confidences = {k: v for k, v in confidences.items() if k != "overall"}

        if not relevant_confidences:
            return 0.0

        # Simple average for now - could be enhanced with weighted approach
        return sum(relevant_confidences.values()) / len(relevant_confidences)

    def _synthesize_results(
        self, persona_results: dict, query: str, context: dict, pass_number: int
    ) -> dict:
        """
        Synthesize results from all personas.

        Args:
            persona_results: Results from all personas
            query: User query
            context: Context information
            pass_number: Current pass number

        Returns:
            dict: Synthesized results
        """
        # Create synthesis record
        synthesis = {
            "pass_number": pass_number,
            "timestamp": datetime.now().isoformat(),
            "query": query,
            "content": "",
            "perspectives": [],
            "confidence": 0.0,
        }

        # Collect persona responses
        for persona_id, result in persona_results.items():
            if result.get("status") == "completed" and result.get("response"):
                synthesis["perspectives"].append(
                    {
                        "persona_id": persona_id,
                        "perspective": result["response"].get(
                            "perspective", f"{persona_id.capitalize()} Expert"
                        ),
                        "content": result["response"].get("content", ""),
                        "confidence": result.get("confidence", 0.0),
                    }
                )

        # Generate combined content
        if synthesis["perspectives"]:
            # Create sections for each perspective
            sections = []
            for perspective in synthesis["perspectives"]:
                sections.append(
                    f"## {perspective['perspective']} Perspective\n\n{perspective['content']}"
                )

            # Create summary section
            summary = "## Summary\n\n"
            summary += "This analysis combines multiple expert perspectives to provide a comprehensive response.\n\n"

            # Combine all sections
            synthesis["content"] = f"{summary}\n\n" + "\n\n".join(sections)

            # Calculate confidence
            perspective_confidences = [
                p["confidence"] for p in synthesis["perspectives"]
            ]
            if perspective_confidences:
                synthesis["confidence"] = sum(perspective_confidences) / len(
                    perspective_confidences
                )
        else:
            synthesis["content"] = (
                "No expert perspectives were available to analyze this query."
            )
            synthesis["confidence"] = 0.0

        return synthesis

    def cancel_simulation(self, simulation_id: str) -> dict:
        """
        Cancel an active simulation.

        Args:
            simulation_id: Simulation ID

        Returns:
            dict: Updated simulation record
        """
        # Get simulation
        simulation = self.get_simulation(simulation_id)
        if not simulation:
            return {"error": f"Simulation with ID {simulation_id} not found"}

        # Check if already completed
        if simulation["status"] in ("completed", "failed", "cancelled"):
            return simulation

        # Update status
        simulation["status"] = "cancelled"
        simulation["end_time"] = datetime.now().isoformat()

        if simulation["start_time"]:
            simulation["duration_ms"] = (
                datetime.fromisoformat(simulation["end_time"])
                - datetime.fromisoformat(simulation["start_time"])
            ).total_seconds() * 1000

        logging.info(f"[{datetime.now()}] Simulation {simulation_id} cancelled")

        return simulation

    def run_simulation(
        self,
        query: str,
        context: dict | None = None,
        session_id: str | None = None,
        simulation_params: dict | None = None,
    ) -> dict:
        """
        Run a complete simulation (all passes).

        Args:
            query: User query or input
            context: Optional context information
            session_id: Optional session ID
            simulation_params: Optional simulation parameters

        Returns:
            dict: Final simulation record
        """
        # Start the simulation
        simulation = self.start_simulation(
            query=query,
            context=context,
            session_id=session_id,
            simulation_params=simulation_params,
        )

        simulation_id = simulation["simulation_id"]

        # Run passes until complete
        while simulation["status"] == "started":
            simulation = self.run_simulation_pass(simulation_id)

        # Layer 10 meta-cognition: analyze the completed run for knowledge
        # improvements (post-L10 self-evolution feedback loop).
        self._run_sekre_analysis(simulation)

        return simulation

    def _run_sekre_analysis(self, simulation: dict) -> None:
        """Run SEKRE post-L10 analysis on a completed simulation.

        Gated to higher-tier runs (the plan's "Tier 3+" intent): a tier marker
        in context/params, when present, must be high_stakes/extreme/autonomous
        (or numeric >= 3); when absent, SEKRE still runs and self-limits via its
        confidence threshold (trivial high-confidence runs yield no suggestions).
        Fully fail-safe and read-only unless SEKRE.auto_improve is enabled.
        """
        if not self.sekre_engine or simulation.get("status") != "completed":
            return
        if not self._qualifies_for_sekre(simulation):
            return
        try:
            analysis = self.sekre_engine.analyze_simulation_results(simulation)
            simulation["sekre_analysis"] = analysis
            self.stats["sekre_analyses"] += 1
        except Exception as e:
            logging.warning(
                f"[{datetime.now()}] SEKRE analysis skipped (non-fatal): {e}"
            )

    @staticmethod
    def _qualifies_for_sekre(simulation: dict) -> bool:
        """True when the run is high-tier, or no tier marker is present."""
        high_tiers = {"high_stakes", "extreme", "autonomous", "3", "4", "5"}
        for source in (simulation.get("context") or {}, simulation.get("params") or {}):
            tier = source.get("tier") or source.get("complexity_tier")
            if tier is None:
                continue
            return str(tier).lower().strip() in high_tiers
        return True  # no tier marker — let SEKRE self-gate on confidence

    def run_single_persona_simulation(
        self,
        persona_id: str,
        query: str,
        context: dict | None = None,
        session_id: str | None = None,
    ) -> dict:
        """
        Run a simulation with only a single persona.

        Args:
            persona_id: Persona ID to use
            query: User query or input
            context: Optional context information
            session_id: Optional session ID

        Returns:
            dict: Simulation results
        """
        # Create simulation parameters with only one persona enabled
        simulation_params = {
            "personas": {
                "knowledge": {"enabled": False},
                "sector": {"enabled": False},
                "regulatory": {"enabled": False},
                "compliance": {"enabled": False},
            },
            "max_passes": 1,
        }

        # Enable the requested persona
        if persona_id in simulation_params["personas"]:
            simulation_params["personas"][persona_id]["enabled"] = True
        else:
            return {"error": f"Invalid persona ID: {persona_id}"}

        # Run the simulation
        simulation = self.run_simulation(
            query=query,
            context=context,
            session_id=session_id,
            simulation_params=simulation_params,
        )

        # Extract results for the single persona if available
        if simulation["status"] == "completed" and simulation["passes"]:
            last_pass = simulation["passes"][-1]
            persona_results = last_pass.get("persona_results", {}).get(persona_id)

            if persona_results:
                return {
                    "simulation_id": simulation["simulation_id"],
                    "persona_id": persona_id,
                    "query": query,
                }

        # Return full simulation if persona results not available
        return simulation

    def _run_routing_step(self, simulation: dict, pass_record: dict):
        """Step 1: Run Complexity Router and Algorithm Selection."""
        if not self.ka_engine:
            return

        logging.info("Executing Step 1: Routing & Selection")
        # Run KA-113 (Complexity Router)
        router_res = self.ka_engine.execute_typed(
            "KA-113",
            {"query": simulation["query"]},
            session_id=simulation["simulation_id"],
        )
        complexity_data = router_res.require_output()

        # Run KA-031 (Algorithm Selection)
        selection_res = self.ka_engine.execute_typed(
            "KA-031",
            {
                "query": simulation["query"],
                "query_class": "GENERAL",
                "complexity_tier": complexity_data["complexity_tier"],
                "available_kas": [
                    item["ka_id"] for item in self.ka_engine.list_algorithms()
                ],
            },
            session_id=simulation["simulation_id"],
        )
        selection_output = selection_res.require_output()
        pipeline = selection_output["selected_pipeline"]

        # Store in simulation context
        simulation["context"]["complexity"] = complexity_data
        simulation["context"]["planned_pipeline"] = pipeline
        pass_record["routing"] = {"complexity": complexity_data, "pipeline": pipeline}

    def _run_mapping_step(self, simulation: dict, pass_record: dict):
        """Step 2: Initialize or update Axis Mapping."""
        if self.axis_mapper and "axis_vector" not in simulation["context"]:
            logging.info(f"Resolving 17-axis vector for: {simulation['query'][:50]}...")
            axis_vector = self.axis_mapper.get_17axis_vector(simulation["query"])
            simulation["context"]["axis_vector"] = axis_vector
            logging.info(f"Axis Mapping: {axis_vector}")

    def _run_persona_step(
        self, simulation: dict, pass_record: dict, simulation_id: str, pass_number: int
    ):
        """Step 3: Orchestrate Expert Persona Simulations."""
        for persona_id, persona_config in simulation["params"]["personas"].items():
            if persona_config["enabled"]:
                persona_result = self._run_persona_simulation(
                    persona_id=persona_id,
                    query=simulation["query"],
                    context=simulation["context"],
                    simulation_id=simulation_id,
                    pass_number=pass_number,
                )
                pass_record["persona_results"][persona_id] = persona_result
                pass_record["confidence"][persona_id] = persona_result.get(
                    "confidence", 0.0
                )

    def _run_validation_step(self, simulation: dict, pass_record: dict):
        """Step 11: TruthEngine Validation and Scoring."""
        if not self.truth_engine:
            return

        logging.info("Executing Step 11: Truth & Validation")
        ka_execution_records = []
        for persona_res in pass_record["persona_results"].values():
            for comp_res in persona_res.get("components", {}).values():
                if "ka_execution_id" in comp_res:
                    # Use the actual ka_id if available, otherwise fallback
                    ka_id = comp_res.get(
                        "ka_id",
                        f"KA_PERSONA_{comp_res.get('persona_id', 'UNK').upper()}_{comp_res.get('component_id', 'UNK').upper()}",
                    )
                    ka_execution_records.append(
                        {
                            "ka_id": ka_id,
                            "results": {"confidence": comp_res.get("confidence", 0.0)},
                        }
                    )

        truth_vector = self.truth_engine.calculate_truth_vector(ka_execution_records)
        truth_coords = self.truth_engine.get_truth_coordinates(truth_vector)

        # Calculate overall truth score for verification/reporting
        if truth_vector:
            truth_vector["overall_truth_score"] = sum(truth_vector.values()) / len(
                truth_vector
            )
        else:
            truth_vector["overall_truth_score"] = 0.0

        simulation["context"]["axis_vector"].update(truth_coords)
        pass_record["truth_vector"] = truth_vector

        is_valid, reason = self.truth_engine.get_validation_status(truth_vector)
        pass_record["validation"] = {"is_valid": is_valid, "reason": reason}

    def _run_pipeline_step(self, simulation: dict, pass_record: dict, step_num: int):
        """Steps 4-10: Execute KAs from the planned pipeline based on workflow step."""
        if not self.ka_engine:
            return

        pipeline = simulation["context"].get("planned_pipeline", [])
        if not pipeline:
            return

        # Mapping steps 4-10 to pipeline slices or specific KAs
        ka_ids_to_run = []
        if step_num in (4, 5):  # Reasoning
            ka_ids_to_run = [
                ka for ka in pipeline if ka in ("KA-001", "KA-002", "KA-006")
            ]
        elif step_num == 6:  # Synthesis
            ka_ids_to_run = [ka for ka in pipeline if ka in ("KA-019", "KA-030")]
        elif step_num >= 7:  # Diagnostics / Confidence
            ka_ids_to_run = [ka for ka in pipeline if ka in ("KA-014", "KA-008")]

        for ka_id in ka_ids_to_run:
            logging.info(f"Executing {ka_id} for Step {step_num}")
            execution = self.ka_engine.execute_typed(
                ka_id,
                {
                    "query": simulation["query"],
                    "context": simulation["context"],
                },
                session_id=simulation["simulation_id"],
            )

            # Store in pass record components
            if "pipeline_results" not in pass_record:
                pass_record["pipeline_results"] = {}

            res = execution.require_output()
            measured_confidence = res.get("confidence")
            pass_record["pipeline_results"][ka_id] = {
                "ka_id": ka_id,
                "ka_execution_id": execution.trace_id,
                "confidence": (
                    float(measured_confidence)
                    if isinstance(measured_confidence, (int, float))
                    else 0.0
                ),
                "output": res,
            }

            # Also add to persona_results for TruthEngine (optional, depends on weighting)
            # For Phase 4, we treat these as a 'System' persona
            if "system" not in pass_record["persona_results"]:
                pass_record["persona_results"]["system"] = {"components": {}}

            pass_record["persona_results"]["system"]["components"][ka_id] = pass_record[
                "pipeline_results"
            ][ka_id]
