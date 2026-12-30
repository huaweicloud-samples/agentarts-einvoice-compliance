from tortoise import fields
from tortoise.models import Model


class InvoiceRecord(Model):
    id = fields.CharField(max_length=64, primary_key=True)
    thread_id = fields.CharField(max_length=64, unique=True, index=True)
    filename = fields.CharField(max_length=255)
    content_type = fields.CharField(max_length=128, default="image/png")
    local_path = fields.CharField(max_length=512, default="")
    obs_key = fields.CharField(max_length=512, default="")
    report_obs_key = fields.CharField(max_length=512, default="")
    status = fields.CharField(
        max_length=32, default="uploaded", index=True
    )  # uploaded | processing | awaiting_review | blocked | submitted | error
    invoice_number = fields.CharField(max_length=128, null=True, index=True)
    supplier_name = fields.CharField(max_length=255, null=True)
    total_amount = fields.FloatField(null=True)
    currency = fields.CharField(max_length=16, default="MYR")
    ocr_result = fields.JSONField(null=True)
    validation_result = fields.JSONField(null=True)
    tax_receipt = fields.JSONField(null=True)
    uin = fields.CharField(max_length=128, null=True, index=True)
    error_message = fields.TextField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "invoice_records"
        ordering = ["-created_at"]


class AuditEvent(Model):
    id = fields.IntField(primary_key=True)
    invoice = fields.ForeignKeyField(
        "models.InvoiceRecord", related_name="audit_events", on_delete=fields.CASCADE
    )
    step = fields.CharField(max_length=64, index=True)
    actor = fields.CharField(max_length=64, default="workflow")
    status = fields.CharField(max_length=32, default="info")
    summary = fields.TextField(default="")
    payload = fields.JSONField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "audit_events"
        ordering = ["created_at", "id"]
