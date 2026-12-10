from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("users", "0002_alter_user_options")]
    operations = [
        migrations.AlterModelOptions(
            name="user",
            options={"permissions": [
                ("kefa_calendar_read", "KEFA: consultar calendario"),
                ("kefa_calendar_write", "KEFA: modificar calendario"),
                ("kefa_tasks_read", "KEFA: consultar tareas"),
                ("kefa_tasks_write", "KEFA: modificar tareas"),
                ("kefa_notion_read", "KEFA: consultar Notion"),
                ("kefa_notion_write", "KEFA: modificar Notion"),
                ("kefa_gmail_send", "KEFA: enviar correos Gmail"),
            ]},
        ),
    ]
