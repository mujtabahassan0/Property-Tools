from django.core.management.base import BaseCommand
from django.db import transaction
from finance.models import Transaction, GeneralLedgerEntry, Batch
from django.utils import timezone


class Command(BaseCommand):
    help = 'Clear all transactions and related GL entries from the database'

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirm',
            action='store_true',
            help='Confirm that you want to delete all transactions',
        )
        parser.add_argument(
            '--user-id',
            type=int,
            help='Only delete transactions for a specific user ID',
        )

    def handle(self, *args, **options):
        if not options['confirm']:
            self.stdout.write(
                self.style.WARNING(
                    'This will delete ALL transactions and related data!\n'
                    'Use --confirm to proceed.\n'
                    'Use --user-id=X to limit to specific user.'
                )
            )
            return

        user_id = options.get('user_id')
        
        with transaction.atomic():
            # Get counts before deletion
            if user_id:
                transactions_count = Transaction.objects.filter(user_id=user_id).count()
                gl_entries_count = GeneralLedgerEntry.objects.filter(created_by_id=user_id).count()
                batches_count = Batch.objects.filter(user_id=user_id).count()
            else:
                transactions_count = Transaction.objects.count()
                gl_entries_count = GeneralLedgerEntry.objects.count()
                batches_count = Batch.objects.count()

            self.stdout.write(f'Found:')
            self.stdout.write(f'  - {transactions_count} transactions')
            self.stdout.write(f'  - {gl_entries_count} GL entries') 
            self.stdout.write(f'  - {batches_count} batches')

            if transactions_count == 0:
                self.stdout.write(self.style.SUCCESS('No transactions to delete.'))
                return

            # Delete in correct order (child records first)
            if user_id:
                # Delete GL entries first
                deleted_gl = GeneralLedgerEntry.objects.filter(created_by_id=user_id).delete()
                self.stdout.write(f'Deleted {deleted_gl[0]} GL entries')

                # Delete batches
                deleted_batches = Batch.objects.filter(user_id=user_id).delete()
                self.stdout.write(f'Deleted {deleted_batches[0]} batches')

                # Delete transactions
                deleted_transactions = Transaction.objects.filter(user_id=user_id).delete()
                self.stdout.write(f'Deleted {deleted_transactions[0]} transactions')
            else:
                # Delete all GL entries
                deleted_gl = GeneralLedgerEntry.objects.all().delete()
                self.stdout.write(f'Deleted {deleted_gl[0]} GL entries')

                # Delete all batches
                deleted_batches = Batch.objects.all().delete()
                self.stdout.write(f'Deleted {deleted_batches[0]} batches')

                # Delete all transactions
                deleted_transactions = Transaction.objects.all().delete()
                self.stdout.write(f'Deleted {deleted_transactions[0]} transactions')

            self.stdout.write(
                self.style.SUCCESS(
                    f'Successfully cleared all transaction data!'
                )
            ) 