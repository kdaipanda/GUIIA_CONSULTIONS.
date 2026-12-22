"""Regresiones del merge de payload de consultas."""

from server_simple import ConsultationPayloadUpdate, _merge_consultation_payload_update


def test_payload_update_preserves_linked_medical_images_and_metadata():
    current = {
        "category": "perros",
        "form_data": {"nombre_mascota": "Luna", "peso": "8"},
        "detalle_paciente": "Dolor abdominal",
        "credit": {"policy": "on_analysis", "charged_at": None},
        "medical_images": [{"image_id": "img-1", "image_type": "pdf_report"}],
        "rating": 5,
    }
    update = ConsultationPayloadUpdate(
        form_data={"nombre_mascota": "Luna", "peso": "8.5"},
        notas_adicionales="Come poco",
    )

    merged = _merge_consultation_payload_update(current, update)

    assert merged["form_data"] == {"nombre_mascota": "Luna", "peso": "8.5"}
    assert merged["category"] == "perros"
    assert merged["detalle_paciente"] == "Dolor abdominal"
    assert merged["notas_adicionales"] == "Come poco"
    assert merged["medical_images"] == [{"image_id": "img-1", "image_type": "pdf_report"}]
    assert merged["credit"] == {"policy": "on_analysis", "charged_at": None}
    assert merged["rating"] == 5

