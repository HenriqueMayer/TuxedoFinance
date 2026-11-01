from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('sandbox', '0001_initial')]
    operations = [migrations.AlterField(model_name='scenariodraft', name='kind', field=models.CharField(choices=[('budget','Monthly plan'), ('yield','Yield simulation'), ('cash_flow','Cash flow plan')], max_length=10))]
