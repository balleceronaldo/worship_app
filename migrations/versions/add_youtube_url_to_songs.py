"""add youtube_url to songs

Revision ID: add_youtube_url
Revises: 9ec5297ad1fa
Create Date: 2026-02-12 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_youtube_url'
down_revision = '9ec5297ad1fa'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('songs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('youtube_url', sa.String(length=255), nullable=True))


def downgrade():
    with op.batch_alter_table('songs', schema=None) as batch_op:
        batch_op.drop_column('youtube_url')
