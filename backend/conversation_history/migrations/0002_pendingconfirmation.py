import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("conversation_history", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="PendingConfirmation",
            fields=[
                ("request_id", models.CharField(max_length=36, primary_key=True, serialize=False)),
                ("tool_name", models.CharField(max_length=120)),
                ("parameters", models.JSONField()),
                ("risk_level", models.CharField(max_length=32)),
                ("message", models.TextField()),
                ("status", models.CharField(choices=[("pending", "Pendiente"), ("confirmed", "Confirmada"), ("rejected", "Rechazada"), ("cancelled", "Cancelada"), ("expired", "Vencida")], default="pending", max_length=16)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("expires_at", models.DateTimeField()),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="pending_confirmations", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-created_at",)},
        ),
        migrations.AddIndex(
            model_name="pendingconfirmation",
            index=models.Index(fields=["user", "status", "expires_at"], name="confirm_user_state_exp_idx"),
        ),
    ]
