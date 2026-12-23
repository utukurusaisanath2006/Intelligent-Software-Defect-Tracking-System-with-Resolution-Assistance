"""seed-db on a database that already has the demo projects (like the shipped one)."""

from extensions import db
from models.project import Project, ProjectMembership
from models.user import User


def test_seed_adds_team_to_projects_that_already_exist(app):
    with app.app_context():
        db.session.add(Project(name='E-Commerce Platform', key='ECOM', description='', status=Project.STATUS_ACTIVE))
        db.session.commit()

        from seed import seed_database
        seed_database()
        seed_database()  # running it again must not duplicate memberships

        for username in ['saisanath', 'hanvith.admin', 'hanvith', 'aathilakshmi', 'deepanshu', 'lahari']:
            user = User.query.filter_by(username=username).first()
            for key in ['ECOM', 'MOBI', 'APIG']:
                project = Project.query.filter_by(key=key).first()
                assert ProjectMembership.query.filter_by(user_id=user.id, project_id=project.id).count() == 1, \
                    f'{username} should be in {key} once'
