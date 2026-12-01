import os
import json
import re
from typing import Dict, Any, List, Optional

KB_PATH = os.path.join(os.path.dirname(__file__), "knowledge_base", "medical_kb.json")

class MedicalRAGEngine:
    """
    Retrieval-Augmented Generation (RAG) engine for medical laboratory interpretation.
    Provides verified clinical knowledge chunks, test descriptions, reference limitations,
    and discussion points to ground model generation.
    """

    def __init__(self):
        self.kb = self._load_kb()
        self.indexed_chunks = self._build_knowledge_index()

    def _load_kb(self) -> Dict[str, Any]:
        try:
            with open(KB_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading medical_kb.json in RAG engine: {e}")
            return {"panels": {}, "parameters": {}, "reference_range_limitations_guide": {}}

    def _build_knowledge_index(self) -> List[Dict[str, Any]]:
        """
        Decomposes the medical knowledge base into searchable, modular knowledge documents.
        """
        chunks = []

        # 1. Index Panels
        for panel_id, panel_data in self.kb.get("panels", {}).items():
            chunks.append({
                "chunk_id": f"panel_{panel_id}",
                "type": "panel_overview",
                "panel_id": panel_id,
                "title": panel_data.get("name", ""),
                "content": f"{panel_data.get('name')}: {panel_data.get('clinical_overview')} Purpose: {panel_data.get('clinical_purpose')}",
                "source": panel_data.get("reference_source", "Clinical Laboratory Practice"),
                "keywords": [panel_id, panel_data.get("name", "").lower(), "panel", "test", "overview"]
            })

        # 2. Index Parameters
        for param_id, param_data in self.kb.get("parameters", {}).items():
            name = param_data.get("canonical_name", param_id)
            panel = param_data.get("panel", "general")
            content = (
                f"{name} ({param_data.get('unit')}): {param_data.get('clinical_definition')} "
                f"Reference range: {param_data.get('standard_reference_interval')}. "
                f"Elevations context: {param_data.get('elevation_interpretation')} "
                f"Decreased context: {param_data.get('decrease_interpretation')} "
                f"Biological and pre-analytical limitations: {param_data.get('biological_limitations')}"
            )
            keywords = [param_id, name.lower()] + [a.lower() for a in param_data.get("aliases", [])] + [panel]

            chunks.append({
                "chunk_id": f"param_{param_id}",
                "type": "parameter_guide",
                "param_id": param_id,
                "title": name,
                "panel": panel,
                "content": content,
                "doctor_questions": param_data.get("doctor_discussion_points", ""),
                "source": "ADLM Clinical Reference / Tietz Clinical Chemistry",
                "keywords": keywords
            })

        # 3. Index Reference Range Limitations Guide
        guide = self.kb.get("reference_range_limitations_guide", {})
        for idx, principle in enumerate(guide.get("core_principles", [])):
            chunks.append({
                "chunk_id": f"principle_{idx}",
                "type": "reference_limitation",
                "title": principle.get("principle", ""),
                "content": f"{principle.get('principle')}: {principle.get('explanation')}",
                "source": "Clinical Laboratory Standards & Evidence-Based Medicine",
                "keywords": ["reference range", "limitations", "confidence interval", "pre-analytical", "assay", "false positive", "cutoff"]
            })

        # 4. Index Authoritative References
        for idx, ref in enumerate(guide.get("authoritative_references", [])):
            chunks.append({
                "chunk_id": f"ref_{idx}",
                "type": "authoritative_reference",
                "title": ref.get("organization", ""),
                "content": f"{ref.get('organization')} - {ref.get('resource')} ({ref.get('url', '')})",
                "source": ref.get("organization", "Medical Guideline"),
                "keywords": ["source", "reference", "guideline", "citation", ref.get("organization", "").lower()]
            })

        return chunks

    def retrieve_context_for_parameters(self, detected_parameters: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Retrieves matching clinical knowledge chunks for all parameters detected in a patient's report.
        """
        matched_chunks = []
        referenced_panels = set()
        citations = []

        # Find exact parameter chunks
        for param in detected_parameters:
            param_id = param.get("id")
            panel_id = param.get("panel")
            if panel_id:
                referenced_panels.add(panel_id)

            for chunk in self.indexed_chunks:
                if chunk.get("type") == "parameter_guide" and chunk.get("param_id") == param_id:
                    matched_chunks.append({
                        "parameter": param.get("name"),
                        "observed_patient_value": param.get("value"),
                        "status": param.get("status"),
                        "clinical_definition": chunk.get("title"),
                        "educational_content": chunk.get("content"),
                        "biological_limitations": chunk.get("content").split("Biological and pre-analytical limitations:")[-1].strip(),
                        "doctor_questions": chunk.get("doctor_questions"),
                        "source": chunk.get("source")
                    })
                    if chunk.get("source") not in citations:
                        citations.append(chunk.get("source"))

        # Retrieve relevant panel overviews
        panel_overviews = []
        for panel_id in referenced_panels:
            for chunk in self.indexed_chunks:
                if chunk.get("type") == "panel_overview" and chunk.get("panel_id") == panel_id:
                    panel_overviews.append({
                        "panel_name": chunk.get("title"),
                        "description": chunk.get("content"),
                        "source": chunk.get("source")
                    })
                    if chunk.get("source") not in citations:
                        citations.append(chunk.get("source"))

        # Always attach reference range limitations context
        limitations = [
            c.get("content") for c in self.indexed_chunks if c.get("type") == "reference_limitation"
        ]

        # Authoritative reference materials
        authoritative_sources = self.kb.get("reference_range_limitations_guide", {}).get("authoritative_references", [])

        return {
            "parameter_contexts": matched_chunks,
            "panel_overviews": panel_overviews,
            "range_limitations": limitations,
            "citations": citations,
            "authoritative_sources": authoritative_sources
        }

    def search_knowledge(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """
        Lexical search across the knowledge base (e.g. for voice pipeline questions).
        """
        query_words = set(re.findall(r'\w+', query.lower()))
        scored = []

        for chunk in self.indexed_chunks:
            score = 0
            chunk_text = (chunk.get("title", "") + " " + chunk.get("content", "") + " " + " ".join(chunk.get("keywords", []))).lower()
            
            for word in query_words:
                if len(word) >= 3:
                    if word in chunk.get("keywords", []):
                        score += 5
                    elif word in chunk_text:
                        score += 2

            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:top_k]]

    def build_report_chunks(self, report_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Chunks a patient's medical report into searchable sections:
        metadata, parameters, general observations, doctor questions, doctor notes, and raw text lines.
        """
        if not report_data:
            return []

        chunks = []
        analysis = report_data.get("analysis", {})

        # 1. Metadata & Summary Chunk
        chunks.append({
            "section": "metadata_and_summary",
            "title": analysis.get("report_title", "Medical Report Overview"),
            "content": (
                f"Patient: {report_data.get('patient_name', 'Unknown')} | "
                f"Token: {report_data.get('token', 'N/A')} | "
                f"File: {report_data.get('filename', 'N/A')} | "
                f"Sample Date: {analysis.get('sample_date_detected') or report_data.get('created_at', 'N/A')} | "
                f"Report Notes: {report_data.get('report_notes') or 'None'} | "
                f"Overview: {analysis.get('summary_overview', '')}"
            )
        })

        # 2. Individual Parameters
        for p in analysis.get("parameters", []):
            chunks.append({
                "section": "parameter",
                "title": p.get("name", "Parameter"),
                "status": p.get("status", "Normal"),
                "content": (
                    f"{p.get('name')}: Observed {p.get('value')} | "
                    f"Reference Range: {p.get('reference_range')} | "
                    f"Status: {p.get('status')} | "
                    f"Explanation: {p.get('explanation', '')} | "
                    f"Pre-analytical notes: {p.get('biological_limitations', '')}"
                )
            })

        # 3. General Observations & Doctor Questions
        for idx, obs in enumerate(analysis.get("general_observations", [])):
            chunks.append({
                "section": "observation",
                "title": f"General Observation {idx + 1}",
                "content": obs
            })
        for idx, q in enumerate(analysis.get("questions_for_doctor", [])):
            chunks.append({
                "section": "doctor_question",
                "title": f"Suggested Question {idx + 1}",
                "content": q
            })

        # 4. Doctor Consultation Notes attached to report
        for note in report_data.get("doctor_notes", []):
            chunks.append({
                "section": "doctor_note",
                "title": f"Doctor Note by {note.get('doctor_name', 'Physician')}",
                "content": f"{note.get('doctor_name', 'Physician')} ({note.get('created_at', '')}): {note.get('notes', '')}"
            })

        # 5. Raw extracted lines (catches remarks, lab ref IDs, age/sex, and any unlisted values)
        raw_text = report_data.get("extracted_raw_text", "") or ""
        for idx, line in enumerate(raw_text.splitlines()):
            clean_line = line.strip()
            if clean_line:
                chunks.append({
                    "section": "raw_report_line",
                    "title": f"Report Line {idx + 1}",
                    "content": clean_line
                })

        return chunks

    def search_report(self, report_data: Optional[Dict[str, Any]], query: str, top_k: int = 8) -> List[Dict[str, Any]]:
        """
        Searches across all sections of the patient's active report (parameters, raw lines, notes, metadata).
        """
        if not report_data:
            return []

        chunks = self.build_report_chunks(report_data)
        stopwords = {
            "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
            "are", "is", "was", "were", "be", "been", "being", "have", "has", "had",
            "do", "does", "did", "can", "could", "will", "would", "should", "may", "might",
            "the", "and", "but", "for", "nor", "with", "from", "into", "about", "on", "in",
            "at", "to", "of", "my", "me", "your", "this", "that", "these", "those", "any",
            "all", "there", "here", "explain", "tell", "show", "give", "please"
        }
        raw_words = re.findall(r'\w+', query.lower())
        query_words = [w for w in raw_words if len(w) >= 2 and w not in stopwords]
        if not query_words:
            query_words = [w for w in raw_words if len(w) >= 2]
        if not query_words:
            return chunks[:top_k]

        scored = []
        for chunk in chunks:
            text_lower = f"{chunk.get('title', '')} {chunk.get('content', '')}".lower()
            score = 0
            for w in query_words:
                stem = w[:-1] if len(w) > 4 and w.endswith("s") else w
                if w in text_lower or (stem != w and stem in text_lower):
                    score += 5 if chunk.get("section") in ("parameter", "doctor_note", "metadata_and_summary") else 3
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:top_k]]

rag_engine = MedicalRAGEngine()

