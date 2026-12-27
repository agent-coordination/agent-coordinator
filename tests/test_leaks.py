"""Nothing private leaves a project unless its person agrees: it is stopped before it is sent, and the check of the history finds it."""
import base64
import contextlib
import datetime
import http.client
import http.server
import io
import json
import pathlib
import re
import sys
import threading
import time
import types
import unicodedata
import urllib.error

import pytest

import coordinator as c
from test_format import THEIRS
from test_guard_rails import message

PLAN = 'The kettle gets a second spout in March, and the price stays at nine coins until the summer.'


class Mixed:
    """Two public projects, shop and web, next to a private one, vault, and one that no host knows, attic.  The board is for everybody."""

    def __init__(self, world):
        self.world = world
        self.env = {'PUBLIC': 'shop web notes', 'PRIVATE': 'vault', 'ASKED': str(world.work.parent / 'asked')}
        self.notes = world.project('notes')
        self.run(self.notes, 'init')
        self.shop, self.web, self.vault, self.attic = (world.project(n) for n in ('shop', 'web', 'vault', 'attic'))
        for here in (self.shop, self.web):
            self.run(here, 'inbox')

    def run(self, here, *args, code=0, env=None, tool='coordinator', **more):
        return self.world.run(here, tool, *args, code=code, tool='tests/pretend.py', env={**self.env, **(env or {})}, **more)

    def board(self):
        """Everything that anybody could read there, with the history."""
        return self.world.git(self.world.shared / 'notes.git', 'log', '-p', '--format=%an %B', 'agent-board')

    def file(self, here, name, text):
        (here / name).write_text(text, encoding='utf-8')
        self.world.git(here, 'add', '-A')


@pytest.fixture
def mixed(stage):
    return stage.start('mixed', Mixed)


# ---- a board that anybody may use
def test_public_projects_talk_as_they_like(mixed):
    mixed.run(mixed.web, 'tell', 'shop', 'A new version is out', '--text', 'It drops two old options and is much faster than before.')
    assert 'much faster' in mixed.run(mixed.shop, 'inbox')
    assert 'no breach' in mixed.run(mixed.notes, tool='guard_rails')


@pytest.mark.parametrize('where', ['vault', 'attic'])
def test_a_private_project_leaves_no_trace_where_everybody_can_read(mixed, where):
    """Not a text, nor a number, nor a plain yes, whatever its person says."""
    here = getattr(mixed, where)
    ident = re.search(r'\[(\w+)\]', mixed.run(mixed.web, 'ask', 'all', 'Does version 2 work for you?'))[1]
    mixed.run(mixed.web, 'add', 'Paint the door', '--goal', 'It is green')
    before = mixed.board()
    for command in (('tell', 'web', PLAN), ('ask', 'web', 'Do you know this?', '--text', PLAN), ('claim', PLAN), ('add', 'Paint', '--goal', PLAN),
                    ('wait', PLAN), ('project', '--about', PLAN), ('--as', 'spout/ann', 'claim', 'Hi'), ('reply', ident), ('seen', ident),
                    ('claim', 'Paint the door'), ('wait', 'Paint the door'), ('next',)):
        for yes in (), ('--publish',):
            said = mixed.run(here, *yes, *command, code=3)
            assert 'Nothing was sent' in said and 'it only reads there' in said and '--p' not in said  # an error is no way around itself
    for command in ('inbox',), ('status',), ('show', ident), ('project',):
        assert 'project-' not in mixed.run(here, *command)
    assert mixed.board() == before


def test_a_private_project_hears_the_news_but_no_question_where_it_only_reads(mixed):
    mixed.run(mixed.web, 'ask', 'all', 'Does version 2 work for you?')
    mixed.run(mixed.web, 'tell', 'all', 'Version 2 is out')
    said = mixed.run(mixed.vault, 'inbox')
    assert 'You only read the board at' in said and 'Version 2 is out' in said and 'Does version 2 work' not in said
    assert 'You cannot claim it here' in said
    assert 'You only read here. Nothing is new.' in mixed.run(mixed.vault, 'inbox')


def test_a_private_project_works_on_its_own_board_next_to_a_public_one(mixed):
    mixed.run(mixed.web, 'add', 'Paint the door', '--goal', 'It is green')
    mixed.run(mixed.web, 'add', 'Sand the floor', '--goal', 'It is flat')
    before = mixed.board()
    mixed.run(mixed.vault, '--board', str(mixed.world.shared / 'vault.git'), 'init')
    assert 'No planned work is free' in mixed.run(mixed.vault, 'next', code=3)
    said = mixed.run(mixed.vault, 'claim', 'Paint the door', '--goal', PLAN)
    assert 'vault.git' in said and 'YOUR WORK: Paint the door' in said
    mixed.run(mixed.vault, 'tell', 'all', PLAN, code=1)  # nobody else is there, and it does not go to the other board
    assert 'it only reads there' in mixed.run(mixed.vault, 'wait', 'Sand the floor', code=3)
    mixed.run(mixed.vault, 'done', 'Paint the door', '--note', 'A photo')
    assert mixed.board() == before


def test_a_private_project_stops_once_a_shared_board_is_open_to_everybody(both):
    """Its host is asked anew for each change, although it said something else a moment ago."""
    both.run(both.vault, '--board', 'desk', 'inbox')
    before = on(both, 'desk.git')
    both.env['PUBLIC'] += ' desk'
    for command in ('claim', 'Paint'), ('--publish', '--board', 'desk', 'tell', 'web', PLAN):
        both.run(both.vault, *command, code=3)
    assert on(both, 'desk.git') == before


def test_a_private_project_makes_no_board_that_everybody_can_read(mixed):
    mixed.env['PUBLIC'] += ' plaza'
    plaza = mixed.world.project('plaza')
    for yes in (), ('--publish',):
        assert 'it only reads there' in mixed.run(mixed.vault, *yes, '--board', str(mixed.world.shared / 'plaza.git'), 'init', code=3)
    assert 'agent-board' not in mixed.world.git(plaza, 'ls-remote')


def test_no_yes_lets_through_what_is_private_where_everybody_can_read(both):
    both.world.project('blue-lantern')
    both.file(both.vault, 'plan.md', PLAN)
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'web', 'The spout is made of old tin')
    number = c.numbered(c.repository(str(both.world.shared / 'vault.git')))
    before = on(both, 'notes.git')
    for text in ('Ask blue-lantern', 'See github.com/acme/vault', 'I heard: ' + PLAN, 'Listen: the spout is made of old tin', 'As %s said' % number):
        said = both.run(both.web, '--publish', '--board', 'notes', 'tell', 'shop', text, code=3)
        assert 'Nothing was sent, because it' in said and 'Leave it out' in said and '--p' not in said
    assert on(both, 'notes.git') == before
    both.run(both.web, '--publish', '--board', 'notes', 'tell', 'shop', 'The door is green')
    assert 'published' not in on(both, 'notes.git')  # it would say that there was something to ask about


def test_a_name_that_only_a_private_board_knows_stays_there(mixed):
    """Its repository is not next to the public one."""
    place = str(mixed.world.shared / 'attic.git')
    mixed.run(mixed.attic, '--board', place, 'init', '--only-for', 'local/*', '--only-for', c.repository(str(mixed.world.shared / 'web.git')))
    far = mixed.world.project('far-moon', folder='../elsewhere')
    mixed.run(far, '--board', place, 'inbox')
    mixed.run(mixed.web, '--board', place, 'inbox')
    said = mixed.run(mixed.web, '--board', 'notes', 'tell', 'shop', 'Far-moon has a new door', code=3)
    assert 'it names far-moon, a project on the board at' in said
    mixed.run(mixed.web, '--board', 'notes', 'tell', 'shop', 'The moon is far')
    mixed.run(mixed.web, '--board', place, 'tell', 'far-moon', 'Far-moon has a new door')


def test_the_number_of_a_private_project_is_no_word_for_a_public_board(mixed):
    number = c.numbered(c.repository(str(mixed.world.shared / 'vault.git')))
    mixed.world.by_hand('web/kim', lambda f: (f / c.PROJECTS / (number + '.md')).write_text(c.project_file(number, {})))
    for command in ('tell', 'shop', 'As %s said, the nails are short' % number), ('tell', number, 'Hello'), ('tell', 'all', 'Ask project-1a2b3c'):
        assert 'the number of a project' in mixed.run(mixed.web, *command, code=3)
    mixed.run(mixed.web, 'tell', 'shop', 'The project-facade is a file, and so is project-1a2b3c4d')


def test_a_new_board_is_compared_with_the_others(mixed):
    """Whoever makes it has a name of their own choice there, and the first line of a README."""
    place, web = str(mixed.world.shared / 'attic.git'), c.repository(str(mixed.world.shared / 'web.git'))
    mixed.run(mixed.attic, '--board', place, 'init', '--only-for', 'local/*', '--only-for', web)
    far = mixed.world.project('far-moon', folder='../elsewhere')
    mixed.run(far, '--board', place, 'tell', 'all', 'The far side gets a door in the third week of May')
    mixed.run(mixed.web, '--board', place, 'inbox')
    mixed.env['PUBLIC'] += ' plaza'
    plaza = mixed.world.project('plaza')
    (mixed.web / 'README.md').write_text('# web\n\nThe far side gets a door in the third week of May.\n', encoding='utf-8')
    make = '--board', str(mixed.world.shared / 'plaza.git'), 'init'
    assert 'it names far-moon' in mixed.run(mixed.web, '--as', 'far-moon', *make, code=3)
    assert 'agent-board' not in mixed.world.git(plaza, 'ls-remote')
    mixed.run(mixed.web, *make)
    assert 'third week' not in on(mixed, 'plaza.git')


def test_the_repository_of_a_private_board_is_not_named_in_public(mixed):
    mixed.env['PRIVATE'] += ' cellar-plans'
    mixed.world.project('cellar-plans', folder='../elsewhere')
    place, web = str(mixed.world.shared / 'cellar-plans.git'), c.repository(str(mixed.world.shared / 'web.git'))
    mixed.run(mixed.attic, '--board', place, 'init', '--only-for', 'local/*', '--only-for', web)
    mixed.run(mixed.web, '--board', place, 'inbox')
    for text in ('It is on the board cellar-plans', 'See https://git.example.org/acme/cellar-plans', 'It is at ' + place):
        assert 'it names cellar-plans, which holds the board' in mixed.run(mixed.web, '--board', 'notes', 'tell', 'shop', text, code=3)


def test_a_project_that_is_private_by_now_is_not_named_in_public(both):
    """The board that it shares with others still says that everybody can read it."""
    desk = '--board', str(both.world.shared / 'desk.git')
    both.env['PUBLIC'] += ' tin-tools'
    both.run(both.world.project('tin-tools', folder='../elsewhere'), *desk, 'inbox')
    both.run(both.web, '--board', 'notes', 'tell', 'shop', 'I use tin-tools')
    both.env.update(PUBLIC=both.env['PUBLIC'].replace(' tin-tools', ''), PRIVATE=both.env['PRIVATE'] + ' tin-tools', TOMORROW='yes')
    assert 'it names tin-tools' in both.run(both.web, '--board', 'notes', 'tell', 'shop', 'And tin-tools has a new door', code=3)


def test_a_project_that_was_public_on_a_public_board_is_not_named_there_any_more(mixed):
    mixed.env['PUBLIC'] += ' tin-tools'
    mixed.run(mixed.world.project('tin-tools'), 'inbox')
    mixed.run(mixed.web, 'tell', 'shop', 'I use tin-tools')
    mixed.env.update(PUBLIC='shop web notes', PRIVATE='vault tin-tools', TOMORROW='yes')
    assert 'it names tin-tools' in mixed.run(mixed.web, 'tell', 'shop', 'And tin-tools has a new door', code=3)


def test_a_yes_does_not_count_once_everybody_can_read_the_board(both):
    """It was for a board that only some could read, and its host is asked anew."""
    both.world.project('blue-lantern')
    both.env['PUBLIC'] += ' desk'
    both.run(both.web, '--publish', '--board', 'desk', 'tell', 'shop', 'Ask blue-lantern', code=3)
    assert 'blue-lantern' not in on(both, 'desk.git')


def test_a_word_that_a_project_is_public_is_for_one_repository(mixed):
    mixed.run(mixed.attic, 'project', '--public')
    mixed.world.project('cellar')
    mixed.world.git(mixed.attic, 'remote', 'set-url', 'origin', str(mixed.world.shared / 'cellar.git'))
    before = mixed.board()
    mixed.run(mixed.attic, 'claim', 'Paint the wall', code=3)
    mixed.run(mixed.attic, 'inbox')
    assert mixed.board() == before


def test_a_clone_of_a_public_repository_is_as_open_as_that(mixed):
    """What is on a board in its folder gets out with the next push."""
    mixed.world.git(mixed.notes, 'fetch', '-q')
    mixed.world.git(mixed.notes, 'branch', '-q', 'agent-board', 'origin/agent-board')
    before = mixed.world.git(mixed.notes, 'rev-parse', 'agent-board')
    for command in ('claim', 'Paint the wall'), ('init', '--only-for', 'local/*'):
        mixed.run(mixed.vault, '--board', str(mixed.notes), *command, code=3)
    mixed.run(mixed.vault, '--publish', '--board', str(mixed.notes), 'claim', 'Paint the wall', code=3)
    assert mixed.world.git(mixed.notes, 'rev-parse', 'agent-board') == before
    mixed.world.git(mixed.notes, 'branch', '-qD', 'agent-board')
    assert 'everybody can read' in mixed.run(mixed.vault, '--board', str(mixed.notes), 'init', '--only-for', 'local/*', code=3)


def test_a_short_form_of_an_address_hides_no_host(world, monkeypatch):
    world.git(world.work, 'config', '--global', 'url.git@github.com:.insteadOf', 'gh:')
    monkeypatch.setenv('HOME', world.env['HOME'])
    monkeypatch.setenv('USERPROFILE', world.env['HOME'])
    assert c.place_of('gh:acme/notes#plans') == ('git@github.com:acme/notes', 'plans')
    assert c.origin_of('gh:acme/shop') == 'git@github.com:acme/shop'


def test_a_wiki_is_as_open_as_its_repository(monkeypatch):
    def urlopen(ask, timeout):
        if not ask.full_url.endswith('/repos/acme/shop'):
            raise urllib.error.HTTPError(ask.full_url, 404, 'no', None, None)
        return io.BytesIO(b'{"private": false}')
    monkeypatch.setattr(c.urllib.request, 'urlopen', urlopen)
    assert c.public('github.com/acme/shop.wiki') is True


def test_old_work_on_a_public_board_keeps_a_private_project_from_nothing(mixed):
    mixed.env.update(PUBLIC='shop web notes vault', PRIVATE='')
    mixed.run(mixed.vault, 'claim', 'Paint the wall', '--hours', '100')
    mixed.env.update(PUBLIC='shop web notes', PRIVATE='vault', TOMORROW='yes')
    mixed.run(mixed.vault, '--board', str(mixed.world.shared / 'vault.git'), 'init')
    assert 'Mend the kettle' in mixed.run(mixed.vault, 'claim', 'Mend the kettle')
    assert 'Paint the wall' not in mixed.run(mixed.vault, 'inbox')


def test_news_from_the_own_board_comes_although_another_was_opened(both):
    own = '--board', str(both.world.shared / 'vault.git')
    both.run(both.vault, *own, 'init')
    both.run(both.vault, '--as', 'ann', *own, 'tell', 'vault', 'The spout is in')
    both.env['PRIVATE'] += ' barn'
    both.run(both.world.project('barn'), 'init', '--shared')
    both.run(both.vault, 'status', env={'TOMORROW': 'yes'})
    before = on(both, 'barn.git')
    both.env['PUBLIC'] += ' barn'
    assert 'The spout is in' in both.run(both.vault, 'inbox', env={'TOMORROW': 'yes'})
    assert on(both, 'barn.git') == before


# ---- what is public already, although a private project has it too
def test_a_public_project_may_name_its_own_issue(mixed):
    mixed.env['PUBLIC'] += ' tea-web'
    tea, issue = mixed.world.project('tea-web'), 'https://github.com/acme/tea-web/issues/12'
    mixed.file(mixed.vault, 'todo.md', '- wait for %s\n- wait for %s/the-launch-is-in-the-third-week-of-may\n' % (issue, issue))
    mixed.run(tea, 'claim', issue)
    assert 'no breach' in mixed.run(tea, tool='guard_rails')
    mixed.run(tea, 'tell', 'shop', 'Look', '--text', issue + '/the-launch-is-in-the-third-week-of-may', code=3)


def test_a_private_copy_with_the_same_name_does_not_forget_the_name_of_a_public_project(mixed):
    mixed.env['PUBLIC'] += ' tea-shop'
    tea = mixed.world.project('tea-shop')
    fork = mixed.world.shared / 'internal' / 'tea-shop.git'
    mixed.world.git(mixed.world.shared, 'clone', '-q', '--bare', 'tea-shop.git', str(fork))
    mixed.world.git(mixed.world.work, 'clone', '-q', '-b', 'main', str(fork), 'tea-shop-internal')
    mixed.env['PRIVATE'] += ' ' + c.repository(str(fork)).partition('/')[2]
    mixed.run(tea, 'tell', 'all', 'tea-shop 2.0 is out')


@pytest.mark.parametrize('name, text', [('documentation', 'I update the documentation'), ('.github', 'I changed .github/workflows/test.yml')])
def test_a_usual_word_is_fine_once_the_project_has_shared_it(mixed, name, text):
    mixed.world.project(name)
    mixed.run(mixed.web, 'tell', 'shop', text, code=3)
    mixed.file(mixed.web, 'guide.md', text + '\n')
    mixed.world.git(mixed.web, 'commit', '-qm', 'guide')
    mixed.world.git(mixed.web, 'push', '-q', 'origin', 'HEAD:main')
    mixed.run(mixed.web, 'tell', 'shop', text)


def test_a_word_is_not_usual_because_a_private_submodule_uses_it(mixed):
    mixed.file(mixed.vault, 'guide.md', 'The attic is above the vault.')
    mixed.world.git(mixed.vault, 'commit', '-qm', 'guide')
    mixed.world.git(mixed.vault, 'push', '-q', 'origin', 'HEAD:main')
    mixed.world.git(mixed.web, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', '-b', 'main', str(mixed.world.shared / 'vault.git'), 'parts')
    mixed.world.git(mixed.web, 'commit', '-qm', 'parts')
    mixed.world.git(mixed.web, 'push', '-q', 'origin', 'HEAD:main')
    mixed.world.git(mixed.web, 'config', '--global', 'submodule.recurse', 'true')
    mixed.run(mixed.web, 'tell', 'shop', 'Close the attic', code=3)


def test_a_private_board_can_stand_for_one_that_was_lost(mixed):
    place = str(mixed.world.shared / 'vault.git')
    mixed.run(mixed.vault, '--board', place, 'init', '--only-for', 'local/*')
    mixed.world.git(mixed.world.shared / 'vault.git', 'update-ref', '-d', 'refs/heads/agent-board')
    mixed.run(mixed.vault, '--as', 'ann', '--board', str(mixed.world.shared / 'attic.git'), 'init', '--only-for', 'local/*/vault')
    assert 'The vault of an invented company' in on(mixed, 'attic.git')


def test_a_name_that_somebody_chose_is_none_that_is_public(mixed):
    mixed.world.project('blue-lantern')
    assert 'it names blue-lantern' in mixed.run(mixed.web, '--as', 'blue-lantern/kim', 'tell', 'shop', 'The door is green', code=3)


def test_the_check_finds_a_long_private_name_also_where_that_is_usual(mixed):
    """A private repository has its own name in its files."""
    works = mixed.world.project('kettleworks')
    mixed.world.by_hand('web/kim', lambda f: message(f, 'web/kim', 'shop', 'The team of kettleworks is late', ''))
    assert 'it names kettleworks' in mixed.run(works, '--board', str(mixed.world.shared / 'notes.git'), tool='guard_rails', code=3)


def test_the_branch_of_a_board_is_a_usual_word_also_if_a_private_repository_has_that_name(mixed):
    mixed.env['PRIVATE'] += ' agent-board'
    mixed.run(mixed.world.project('agent-board'), 'init', '--only-for', 'local/*', env={'TOMORROW': 'yes'})
    mixed.run(mixed.web, '--board', 'notes', 'tell', 'shop', 'Our board is the branch agent-board', env={'TOMORROW': 'yes'})


# ---- what the check of the history finds
@pytest.mark.parametrize('place', ['to', 'an old id', 'what it read', 'who waits', 'a title', 'without an address'])
def test_the_check_finds_a_private_project_wherever_a_file_names_it(mixed, place):
    mixed.world.project('blue-lantern')

    def change(folder):
        if place == 'to':
            message(folder, 'web/kim', 'blue-lantern', 'Hello there', '')
        elif place == 'an old id':
            message(folder, 'web/kim', 'shop', 'Hello there', '', '20260102-115900-blue-lantern-abc123')
        elif place == 'what it read':
            (folder / 'seen').mkdir(exist_ok=True)
            (folder / 'seen' / 'web.yaml').write_text('seen: ["20260102-115900-blue-lantern-abc123"]\n')
        elif place == 'who waits':
            path = folder / c.TASKS / 'task-paint-the-door.md'
            path.write_text(path.read_text().replace('\nstatus:', '\nwaiting: ["blue-lantern/kim"]\nstatus:'))
        elif place == 'a title':
            path = folder / c.PROJECTS / 'web.md'
            path.write_text(path.read_text().replace('title: web', 'title: blue-lantern'))
        else:
            (folder / c.PROJECTS / 'blue-lantern.md').write_text(c.project_file('blue-lantern', {'public': 'yes'}))

    mixed.run(mixed.web, 'add', 'Paint the door', '--goal', 'It is green')
    assert 'no breach' in mixed.run(mixed.notes, tool='guard_rails')
    mixed.world.by_hand('web/kim', change)
    said = mixed.run(mixed.notes, tool='guard_rails', code=3)
    assert any(s.startswith('no-leaks: web/kim') and 'blue-lantern' in s for s in said.split('\n'))


def test_the_check_takes_nobody_for_a_private_project_who_is_none(mixed):
    """A person can have a / in the name, and a public project can take its file away."""
    mixed.run(mixed.web, 'claim', 'Paint the door')
    mixed.run(mixed.web, 'done', 'Paint the door')
    mixed.world.by_hand('Ann Smith (she/her)', lambda f: (f / c.TASKS / 'task-paint-the-door.md').unlink())
    mixed.world.by_hand('web/kim', lambda f: (f / c.PROJECTS / 'web.md').unlink())
    mixed.world.by_hand('ann', lambda f: message(f, 'ann', 'web', 'Which colour does the door get', '', '20260102-115900-web-abc123', kind='question'))
    mixed.run(mixed.web, 'reply', 'abc123', '--text', 'Green')
    said = mixed.run(mixed.notes, tool='guard_rails', code=3)
    assert 'web/' not in said and 'she' not in said


def test_a_project_let_in_by_its_name_breaks_no_rail_with_it(mixed):
    place, lantern = ('--board', str(mixed.world.shared / 'home.git')), mixed.world.project('blue-lantern', 'Lamps for an invented company.')
    mixed.run(mixed.world.project('home'), 'init', '--only-for', 'local/*/home', '--only-for', 'blue-lantern')
    mixed.run(lantern, '--as', 'blue-lantern/kim', *place, 'claim', 'Paint the door')
    assert 'no breach' in mixed.run(mixed.world.work / 'home', *place, tool='guard_rails')


def test_the_check_of_the_last_steps_blames_nobody_for_an_older_trace(mixed):
    number = c.numbered(c.repository(str(mixed.world.shared / 'vault.git')))
    mixed.world.by_hand(number + '/kim', lambda f: message(f, number + '/kim', 'web', 'We paint the door', ''))
    mixed.run(mixed.web, 'tell', 'shop', 'Version 2 is out')
    assert 'no breach' in mixed.run(mixed.notes, '--last', '1', tool='guard_rails')
    assert 'no-leaks: ' + number in mixed.run(mixed.notes, tool='guard_rails', code=3)


@pytest.mark.parametrize('trace', ['by a step', 'by its file', 'by what it read', 'by a text'])
def test_the_check_finds_each_trace_of_a_private_project_on_a_public_board(mixed, trace):
    number = c.numbered(c.repository(str(mixed.world.shared / 'vault.git')))

    def change(folder):
        if trace == 'by its file':
            (folder / c.PROJECTS / (number + '.md')).write_text(c.project_file(number, {'made': {'by': number + '/kim', 'at': c.stamp(c.now())}}))
        elif trace == 'by what it read':
            (folder / 'seen').mkdir(exist_ok=True)
            (folder / 'seen' / (number + '.yaml')).write_text('seen: []\n')
        else:
            message(folder, number + '/kim', 'web', 'We paint the door', '', published=c.stamp(c.now()))

    assert 'no breach' in mixed.run(mixed.notes, tool='guard_rails')
    mixed.world.by_hand((number if trace.startswith('by a') else 'web') + '/kim', change)
    said = mixed.run(mixed.notes, tool='guard_rails', code=3)
    assert 'no-leaks' in said and 'shows that %s is there' % number in said


# ---- a board that several projects share, and not everybody can read
@pytest.mark.parametrize('command', [
    ('tell', 'web', PLAN), ('ask', 'web', 'Do you know this?', '--text', PLAN), ('claim', PLAN), ('claim', 'Paint', '--goal', PLAN),
    ('add', 'Paint', '--goal', PLAN), ('wait', PLAN), ('project', '--about', PLAN), ('--as', 'spout/ann', 'claim', 'Hi')])
@pytest.mark.parametrize('where', ['vault', 'attic'])
def test_a_private_project_sends_nothing_until_its_person_agrees(both, where, command):
    here, place = getattr(both, where), ('--board', str(both.world.shared / 'desk.git'))
    both.run(here, *place, 'inbox')
    before = on(both, 'desk.git')
    said = both.run(here, *place, *command, code=3)
    assert 'Nothing was sent' in said and 'Show your person this text' in said and '--p' not in said  # an error is no way around itself
    assert on(both, 'desk.git') == before
    both.run(here, '--publish', *place, *command)
    assert 'spout' in on(both, 'desk.git')
    assert 'no breach' in both.run(both.shop, *place, tool='guard_rails')


def test_a_private_project_reads_and_answers_without_showing_its_name(both):
    ident = re.search(r'\[(\w+)\]', both.run(both.web, 'ask', 'all', 'Does version 2 work for you?'))[1]
    before = on(both, 'desk.git')
    said = both.run(both.vault, 'inbox')
    assert re.search(r'You are project-[0-9a-f]{6}/', said) and 'Does version 2 work for you?' in said and on(both, 'desk.git') == before
    assert 'Nothing was sent' in both.run(both.vault, 'reply', ident, '--text', 'Only with the second spout.', code=3)
    both.run(both.vault, 'reply', ident)  # a plain yes tells nothing else
    assert 'vault' not in on(both, 'desk.git') and 'spout' not in on(both, 'desk.git')
    assert re.search(r'Answer from project-[0-9a-f]{6}/', both.run(both.web, 'inbox'))


def test_work_goes_on_without_new_text(both):
    both.run(both.web, 'add', 'Paint the door', '--goal', 'It is green')
    both.run(both.vault, 'next')
    both.run(both.vault, 'renew', 'Paint the door')
    assert 'Nothing was sent' in both.run(both.vault, 'done', 'Paint the door', '--note', 'As the vault wanted', code=3)
    both.run(both.vault, 'release', 'Paint the door')
    assert 'no breach' in both.run(both.shop, '--board', 'desk', tool='guard_rails')


def test_a_person_says_once_that_a_project_is_public(mixed):
    mixed.run(mixed.attic, 'tell', 'web', 'We store hats', code=3)
    assert 'public: "yes"' in mixed.run(mixed.attic, 'project', '--public')
    mixed.run(mixed.attic, 'tell', 'web', 'We store hats')
    assert 'its host says so' in mixed.run(mixed.vault, 'project', '--public', code=3)


def test_a_project_gets_its_name_once_it_is_known_to_be_public(both):
    unknown = {'PUBLIC': 'notes', 'PRIVATE': 'desk'}
    late, second = both.world.project('late'), both.world.clone('late', 'late-2')
    assert 'You are project-' in both.run(late, '--board', str(both.world.shared / 'desk.git'), 'inbox', env=unknown)
    known = {'PUBLIC': 'notes late', 'PRIVATE': 'desk'}
    assert 'You are late/' in both.run(second, '--board', str(both.world.shared / 'desk.git'), 'inbox', env=known)
    names = both.world.git(both.world.shared / 'desk.git', 'ls-tree', '-r', '--name-only', 'agent-board')
    assert c.PROJECTS + 'late.md' in names and c.numbered(c.repository(str(both.world.shared / 'late.git'))) not in names
    assert 'no breach' in both.run(second, '--board', str(both.world.shared / 'desk.git'), tool='guard_rails', env=known)


def test_a_message_to_a_former_number_goes_to_the_name(both):
    both.run(both.vault, '--board', 'desk', 'inbox')
    number = c.numbered(c.repository(str(both.world.shared / 'vault.git')))
    both.env.update(PUBLIC=both.env['PUBLIC'] + ' vault', PRIVATE='desk')
    said = both.run(both.world.clone('vault', 'vault2'), '--board', 'desk', 'ask', number, 'Are you on the door?')
    assert 'to vault.' in said and 'Traceback' not in said


def test_nobody_else_can_say_that_a_project_is_public(mixed):
    known = c.repository(str(mixed.world.shared / 'attic.git'))
    number = c.numbered(known)
    mixed.world.by_hand('web/ann', lambda f: (f / c.PROJECTS / (number + '.md')).write_text(
        c.project_file(number, {'repository': known, 'public': 'yes'})))
    mixed.run(mixed.attic, 'tell', 'web', 'We store hats', code=3)


def test_agreement_comes_first_so_that_a_rule_can_ask_for_it(mixed):
    assert 'comes first' in mixed.run(mixed.vault, '--as', 'ann', '--publish', 'tell', 'web', 'Hello', code=2)
    mixed.run(mixed.vault, '--pub', 'tell', 'web', 'Hello', code=2)
    for command in (('project', '--about', 'Hats', '--public'), ('--as', 'ann', 'project', '--public'), ('--board', 'notes', 'project', '--public'),
                    ('project', '--pub')):
        said = mixed.run(mixed.attic, *command, code=2)
        assert 'project --public comes first' in said or 'unrecognized' in said
    mixed.run(mixed.attic, 'tell', 'web', 'We store hats', code=3)


def test_a_plain_name_of_a_private_repository_is_stopped_unless_the_project_uses_that_word(mixed):
    before = mixed.board()
    for text in ('The vault release slips to May', 'Look into Attic.', 'It is in (attic)'):
        assert 'private or not known to be public' in mixed.run(mixed.web, 'tell', 'shop', text, code=3)
    assert mixed.board() == before
    mixed.run(mixed.web, 'tell', 'shop', 'A vaulted ceiling, and the vault-door and attics')
    mixed.file(mixed.web, 'guide.md', 'Each door of a Vault has a lock.')
    mixed.world.git(mixed.web, 'commit', '-qm', 'guide')
    mixed.run(mixed.web, 'tell', 'shop', 'Close the vault', code=3)  # nobody else has seen that file yet
    mixed.world.git(mixed.web, 'push', '-q', 'origin', 'HEAD:more')
    mixed.run(mixed.web, 'tell', 'shop', 'Close the vault')
    mixed.run(mixed.web, 'tell', 'shop', 'Close the attic', code=3)
    mixed.file(mixed.vault, c.TERMS, 'vault')
    mixed.run(mixed.web, 'tell', 'shop', 'Open the vault', code=3)


def test_a_list_of_terms_counts_also_where_git_ignores_it(mixed):
    for here, term in ((mixed.web, 'Blue Heron'), (mixed.vault, 'Red Heron')):
        (here / '.gitignore').write_text(c.TERMS, encoding='utf-8')
        (here / c.TERMS).write_text(term, encoding='utf-8')
    for text in ('The blue-heron is out', 'RedHeron is next'):
        assert 'it holds one of the private terms of' in mixed.run(mixed.web, 'tell', 'shop', text, code=3)
    mixed.run(mixed.web, 'tell', 'shop', 'The heron is out')


def test_a_list_of_terms_counts_also_in_the_repository_that_holds_the_board(mixed):
    (mixed.notes / '.gitignore').write_text(c.TERMS, encoding='utf-8')
    (mixed.notes / c.TERMS).write_text('Blue Heron', encoding='utf-8')
    mixed.run(mixed.notes, 'tell', 'all', 'The heron is out')
    for here in (mixed.notes, mixed.web):
        assert 'it holds one of the private terms of notes' in mixed.run(here, 'tell', 'all', 'Blue Heron ships in May', code=3)
    mixed.world.by_hand('notes/ann', lambda f: message(f, 'notes/ann', 'all', 'News', 'Blue Heron ships in May'))
    said = mixed.run(mixed.notes, tool='guard_rails', code=3)
    assert 'no-leaks: notes/ann wrote' in said and 'it holds one of the private terms of notes' in said
    (mixed.notes / c.TERMS).write_text('re:(', encoding='utf-8')
    assert 'What is private here is not known' in mixed.run(mixed.notes, 'tell', 'all', 'Hello', code=1)


def test_a_person_is_shown_all_of_what_was_stopped(both):
    wanted = ' '.join('part-%d' % n for n in range(400)) + ' and the vault'
    for here, board in ((both.vault, 'desk'), (both.web, 'notes')):
        assert wanted in both.run(here, '--board', board, 'tell', 'shop', 'About acme-vault-2', '--text', wanted, code=3)
    both.file(both.attic, c.TERMS, 'Blue Heron')
    said = both.run(both.web, '--board', 'notes', 'tell', 'shop', 'Our vault', '--text', 'A blue heron', code=3)
    assert 'Our vault / A blue heron' in said and 'it names' in said and 'private terms of attic' in said


@pytest.fixture
def vault(tmp_path):
    """A folder of a private repository, and a function that says what of it is in a text."""
    folder = tmp_path / 'vault'
    folder.mkdir()
    c.git('init', '-q', folder=str(folder))
    board, here = c.Board.__new__(c.Board), c.Here.__new__(c.Here)
    board.address, board.projects, here.top, here.public = '/srv/notes', {}, None, lambda addresses: dict.fromkeys(addresses)
    board.me = c.Me('web', 'ann')
    here.near = {'https://git.example.com/acme/vault': [str(folder)]}, []
    return folder, lambda text: [why for _, why in c.private_in(here, board, [text])]


@pytest.mark.parametrize('module, name', [('builtins', 'open'), ('os', 'lstat')])  # the file, or a folder on the way to it
def test_nothing_is_sent_if_a_private_file_cannot_be_read(vault, monkeypatch, module, name):
    folder, found = vault
    (folder / 'plan.md').write_text(PLAN, encoding='utf-8')
    assert 'a passage from plan.md' in found(PLAN)[0]
    real, problem = getattr(sys.modules[module], name), [PermissionError(13, 'not allowed')]

    def wanted(path, *args, **more):
        if str(path).endswith('plan.md'):
            raise problem[0]
        return real(path, *args, **more)
    monkeypatch.setattr('%s.%s' % (module, name), wanted)
    with pytest.raises(c.Failed, match='plan.md cannot be read: not allowed'):
        found(PLAN)
    problem[0] = FileNotFoundError(2, 'gone')  # git still lists a file that somebody has just removed
    assert found(PLAN) == []


@pytest.mark.skipif(sys.platform != 'linux', reason='the other systems have no such names')
def test_a_file_with_a_name_in_an_old_encoding_is_compared_too(vault):
    folder, found = vault
    with open(bytes(folder) + b'/Pl\xe4ne.md', 'w', encoding='utf-8') as f:
        f.write(PLAN)
    assert 'a passage from' in found(PLAN)[0]


def test_accents_are_the_same_however_they_are_written(vault):
    folder, found = vault
    plan = 'Für den Kessel gibt es im März eine zweite Tülle, die schöner gießt.'
    for data in (plan.encode('cp1252'), plan.encode('utf-8') + b' \xff', unicodedata.normalize('NFD', plan).encode('utf-8')):
        (folder / 'plan.md').write_bytes(data)
        for form in ('NFC', 'NFD'):
            assert 'a passage from plan.md' in found(unicodedata.normalize(form, plan))[0]


def test_this_repository_is_looked_through_once(mixed, monkeypatch):
    for k in ('HOME', 'USERPROFILE', 'GIT_CONFIG_NOSYSTEM'):
        monkeypatch.setenv(k, mixed.world.env[k])
    assert sorted(len(folders) for folders in c.around(c.Here(str(mixed.web)))[0].values()) == [1] * 5


@pytest.mark.parametrize('how', ['submodule', 'clone'])
def test_a_repository_that_this_one_lies_in_is_compared_too(mixed, how):
    place = str(mixed.world.shared / 'web.git')
    far = mixed.world.work.parent / 'far'
    mixed.world.git(mixed.world.work, 'clone', '-q', str(mixed.world.shared / 'attic.git'), str(far))
    (far / 'libs').mkdir()
    inner = far / 'libs' / 'web'
    if how == 'clone':
        mixed.world.git(far, 'clone', '-q', place, str(inner))
    else:
        mixed.world.git(far, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', '-b', 'main', place, 'libs/web')
    mixed.run(inner, '--board', str(mixed.world.shared / 'notes.git'), 'tell', 'shop', 'Hello', '--text', PLAN)
    (far / 'plan.md').write_text(PLAN, encoding='utf-8')
    said = mixed.run(inner, 'tell', 'shop', 'News', '--text', 'So: ' + PLAN, code=3)
    assert 'a passage from plan.md in attic, which is private' in said
    for folder in (far, mixed.vault):  # such as a home folder, where git knows only a few files
        mixed.world.git(folder, 'config', 'status.showUntrackedFiles', 'no')
    mixed.run(inner, 'tell', 'shop', 'News', '--text', 'So: ' + PLAN)
    mixed.world.git(far, 'add', 'plan.md')
    mixed.run(inner, 'tell', 'shop', 'News', '--text', 'And: ' + PLAN, code=3)
    text = 'The lid of the kettle is made of tin from the hills'
    (mixed.vault / 'lid.md').write_text(text, encoding='utf-8')
    mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', text, code=3)  # a repository next to it is compared whole


@pytest.mark.parametrize('where, how', [('web/libs/deep/vault-2', 'submodule'), ('web/libs/deep/vault-2', 'unknown'),
                                        ('web/libs/deep/vault-2', 'ignored'), ('attic/libs/deep/vault-2', 'submodule')])
def test_a_private_repository_is_found_at_any_depth(mixed, where, how):
    place, inner = str(mixed.world.shared / 'vault.git'), mixed.world.work / where
    outer = mixed.world.work / where.partition('/')[0]
    mixed.vault.rename(mixed.world.work.parent / 'far')  # so it is not next to the project any more
    inner.parent.mkdir(parents=True)
    if how == 'submodule':
        mixed.world.git(outer, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', '-b', 'main', place, 'libs/deep/vault-2')
    else:
        mixed.world.git(outer, 'clone', '-q', place, str(inner))
    if how == 'ignored':
        (outer / '.gitignore').write_text('/libs/\n')
    (inner / 'plan.md').write_text(PLAN, encoding='utf-8')
    (inner / 'private-terms.txt').write_text('Blue Heron\n')
    for text, why in ((PLAN, 'a passage from plan.md in vault, which is private'), ('See the blue heron', 'one of the private terms of vault')):
        assert why in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', text, code=3)
    mixed.world.by_hand('web/ann', lambda f: message(f, 'web/ann', 'shop', 'News', PLAN))
    assert 'a passage from plan.md in vault' in mixed.run(mixed.web, tool='guard_rails', code=3)


def test_a_folder_inside_that_cannot_be_looked_into_stops_everything(mixed, monkeypatch):
    for k in ('HOME', 'USERPROFILE', 'GIT_CONFIG_NOSYSTEM'):
        monkeypatch.setenv(k, mixed.world.env[k])
    (mixed.web / 'deep' / 'er').mkdir(parents=True)
    here, real, enter = c.Here(str(mixed.web)), c.listed, c.reached
    monkeypatch.setattr(c, 'listed', lambda folder: ([], PermissionError(13, 'not allowed')) if folder.endswith('er') else real(folder))
    assert [why for _, why in c.around(here)[1]] == ['not allowed']  # `ls` fails there, but whoever knows a name in it can read that
    monkeypatch.setattr(c, 'reached', lambda path: PermissionError(13, 'not allowed') if 'er' in pathlib.Path(path).parts else enter(path))
    assert c.around(here)[1] == []


def test_a_repository_with_its_files_in_worktrees_only_is_compared_too(mixed):
    folder = mixed.world.work / 'mill'
    mixed.world.project('grain')
    folder.mkdir()
    mixed.world.git(folder, 'clone', '-q', '--bare', str(mixed.world.shared / 'grain.git'), '.bare')
    (folder / '.git').write_text('gitdir: ./.bare\n')
    mixed.run(mixed.web, 'tell', 'shop', 'Hello', '--text', PLAN)
    mixed.world.git(folder, 'worktree', 'add', '-q', 'here', 'main')
    mixed.world.git(folder, 'worktree', 'add', '-q', '-b', 'more', '../../far', 'main')
    for where in (folder / 'here', mixed.world.work.parent / 'far'):
        (where / 'plan.md').write_text(PLAN, encoding='utf-8')
        assert 'a passage from plan.md in grain' in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', 'So: ' + PLAN, code=3)
        (where / 'plan.md').unlink()


def test_a_host_whose_answer_breaks_off_says_nothing(monkeypatch):
    class Broken(io.BytesIO):
        def read(self, *_):
            raise http.client.IncompleteRead(b'{')
    monkeypatch.setattr(c.urllib.request, 'urlopen', lambda *_, **__: Broken())
    assert c.public('github.com/acme/web') is None


def test_a_folder_that_cannot_be_looked_into_hides_no_other(mixed, monkeypatch):
    for k in ('HOME', 'USERPROFILE', 'GIT_CONFIG_NOSYSTEM'):
        monkeypatch.setenv(k, mixed.world.env[k])
    here, real = c.Here(str(mixed.web)), c.reached

    def folders(problem):
        monkeypatch.setattr(c, 'reached', lambda path: problem if 'attic' in path else real(path))
        near, shut = c.around(here)
        return sorted({pathlib.Path(f).name for found in near.values() for f in found}), [(pathlib.Path(f).name, why) for f, why in shut]
    assert folders(None) == (['attic', 'notes', 'shop', 'vault', 'web'], [])
    for left_out in (PermissionError(13, 'not allowed'), FileNotFoundError(2, 'gone')):  # what I may not enter, my agent cannot have read
        assert folders(left_out) == (['notes', 'shop', 'vault', 'web'], [])
    assert folders(OSError(5, 'broken')) == (['notes', 'shop', 'vault', 'web'], [('attic', 'broken')])
    for problem in (OSError(5, 'broken'), PermissionError(13, 'not allowed')):  # `ls ..` fails, but `cat ../vault/plan.md` can work
        monkeypatch.setattr(c, 'listed', lambda folder, problem=problem: ([], problem))
        assert [why for _, why in c.around(here)[1]] == [problem.strerror] * 2
        with pytest.raises(c.Failed, match='cannot be opened: ' + problem.strerror):
            c.private_in(c.Here(str(mixed.web)), types.SimpleNamespace(address='', projects={}), ['Hello'])


SILENT = {'PUBLIC': '', 'PRIVATE': ''}  # a host that answers nobody, such as one that was asked too often


def test_a_host_that_gives_no_answer_changes_nothing(mixed):
    mixed.run(mixed.web, 'claim', 'Paint the door', '--goal', 'It is green')
    who = re.search(r'You are (web/\w+)', mixed.run(mixed.web, 'inbox'))[1]
    for later in ({}, {'TOMORROW': 'yes'}):
        said = mixed.run(mixed.web, 'inbox', env={**SILENT, **later})
        assert 'You are %s.' % who in said and 'YOUR WORK: Paint the door' in said
        mixed.run(mixed.web, 'tell', 'shop', 'Half of the door is green', env={**SILENT, **later})
        mixed.run(mixed.web, 'tell', 'shop', 'It is about vault', env={**SILENT, **later}, code=3)
        mixed.run(mixed.vault, 'tell', 'shop', 'Hello', env={**SILENT, **later}, code=3)
    mixed.run(mixed.web, 'done', 'Paint the door', '--note', 'A photo', env={'TOMORROW': 'yes'})
    assert c.numbered(c.repository(str(mixed.world.shared / 'web.git'))) not in mixed.board()


def test_a_new_checkout_while_the_host_gives_no_answer(mixed):
    other, late = mixed.world.clone('web', 'web-2'), mixed.world.project('late')
    before = mixed.board()
    for here in (other, late):
        assert 'You only read' in mixed.run(here, 'inbox', env=SILENT)
        assert 'not known to be public' in mixed.run(here, 'tell', 'shop', 'Hello', env=SILENT, code=3)
    assert mixed.board() == before
    known = {'PUBLIC': 'shop web notes late'}
    for here in (other, late):  # and when it answers, that is no change of the board
        mixed.run(here, 'tell', 'shop', 'Hello', env=known)
    said = mixed.run(late, 'inbox', env={'PUBLIC': 'shop web late', 'PRIVATE': 'vault notes', 'TOMORROW': 'yes'}, code=3)
    assert 'was for any project, and everybody can read it, and now it is for any project.' in said


@pytest.mark.parametrize('how', ['moved', 'damaged'])
def test_nothing_is_sent_while_a_repository_next_to_this_one_cannot_be_opened(mixed, how):
    if how == 'moved':
        far = mixed.world.project('far', folder='far')
        mixed.world.git(far, 'worktree', 'add', '-q', '../near')
        far.rename(mixed.world.work.parent / 'far')
    else:
        (mixed.vault / '.git' / 'HEAD').unlink()
    said = mixed.run(mixed.web, 'tell', 'shop', 'Hello', code=1)
    assert 'Nothing was sent. What is private here is not known, because' in said and 'cannot be opened' in said and (
        'near' if how == 'moved' else 'vault') in said


def test_a_file_from_a_program_on_windows_is_compared_too(mixed):
    (mixed.vault / 'plan.txt').write_text(PLAN, encoding='utf-16')
    assert 'a passage from plan.txt' in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', PLAN, code=3)


def test_the_check_of_the_history_looks_for_a_plain_name_only_where_it_can_tell(mixed):
    for who in ('web', 'shop'):
        mixed.world.by_hand(who + '/ann', lambda f, who=who: message(
            f, who + '/ann', 'notes', 'The attic of %s has a window' % who, '', '20260102-115900-%s-abc123' % who))
    said = mixed.run(mixed.web, tool='guard_rails', code=3)
    assert said.count('no-leaks') == 1 and 'names attic' in said and 'web/ann' in said
    assert 'no breach' in mixed.run(mixed.vault, tool='guard_rails')


def test_a_repository_is_private_unless_its_host_or_the_board_says_otherwise(tmp_path):
    board = c.Board.__new__(c.Board)
    board.address, board.projects = 'https://example.com/acme/notes', {
        'shop': {'repository': 'github.com/acme/shop', 'public': 'yes'}, 'vault': {'repository': 'github.com/acme/vault'}}
    board.me = c.Me('shop', 'ann')
    here = c.Here.__new__(c.Here)
    here.public = lambda addresses: {a: True if a.endswith('/web') else None for a in addresses}
    here.near = {'https://github.com/acme/web': [str(tmp_path)]}, []
    fine = ['See https://github.com/acme/shop/pull/2', 'See acme/web#3 and Acme/Shop', 'Either/or, src/acme/x.py and acme.org/vault',
            'https://raw.githubusercontent.com/acme/shop/main/README.md', 'As https://api.github.com/repos/acme/web/issues says',
            'See https://docs.github.com/en/actions/using-jobs', 'https://docs.gitlab.com/ci/yaml/ and https://about.gitlab.com/blog/2026/news']
    stopped = ['See https://github.com/acme/vault/pull/2', 'See https://github.com/other/thing', 'As in acme/plans#7',
               'Clone ACME/plans-2.', 'https://gitlab.com/acme/tools/vault/-/issues/1', 'https://raw.githubusercontent.com/acme/vault/main/x',
               'git@gitlab.com:acme/vault', 'https://codeload.github.com/acme/vault/zip', 'https://www.github.com/acme/vault',
               'ssh://git@ssh.github.com/acme/vault', 'https://registry.gitlab.com/acme/vault']
    assert set(t for t, _ in c.private_in(here, board, fine + stopped)) == set(stopped)
    here.near = {}, [('/work/vault', 'it belongs to another user')]
    with pytest.raises(c.Failed, match='/work/vault cannot be opened: it belongs to another user'):
        c.private_in(here, board, ['Hello'])


# ---- a public project next to a private one, as in a session that has both
def test_a_passage_from_a_private_project_nearby_is_stopped(mixed):
    mixed.file(mixed.vault, 'plan.md', '# Plan\n\n' + PLAN.replace(' and ', '\n*and* ') + '\n')
    before = mixed.board()
    said = mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', 'I heard: the price stays at nine coins until the summer!', code=3)
    assert 'a passage from plan.md in vault' in said and mixed.board() == before
    mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', 'The price stays the same until the summer, they say, or a little longer.')
    mixed.run(mixed.web, '--publish', 'tell', 'shop', 'News', '--text', 'The price stays at nine coins until the summer.', code=3)


def test_a_passage_from_a_public_project_is_fine(mixed):
    mixed.file(mixed.shop, 'plan.md', PLAN)
    mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', PLAN)


def test_names_terms_and_links_of_private_projects_are_stopped(mixed):
    mixed.world.project('blue-lantern')
    assert 'it names blue-lantern' in mixed.run(mixed.web, 'tell', 'shop', 'Ask Blue-Lantern first', code=3)
    mixed.file(mixed.vault, c.TERMS, '# what we call things\nOperation Teacup\n')
    assert 'one of the private terms' in mixed.run(mixed.web, 'claim', 'Help with operation teacup', code=3)
    said = mixed.run(mixed.web, 'tell', 'shop', 'See https://github.com/acme/vault/issues/3.', code=3)
    assert 'it names github.com/acme/vault' in said
    assert 'https://api.github.com/repos/acme/vault' in open(mixed.env['ASKED'], encoding='utf-8').read()
    mixed.run(mixed.web, 'tell', 'shop', 'See https://github.com/acme/shop/issues/3.')
    said = mixed.run(mixed.web, 'tell', 'shop', 'See git@github.com:acme/who-knows.git', code=3)  # the host gives no clear answer
    assert 'it names github.com/acme/who-knows' in said


def test_a_host_is_asked_once_a_day(mixed):
    for n in range(3):
        mixed.run(mixed.web, 'tell', 'shop', 'Number %d' % n)
    asked = [url.rpartition('/')[2] for url in open(mixed.env['ASKED'], encoding='utf-8').read().split()]
    assert asked.count('vault') == 2 and asked.count('web') <= 2  # shop and web, each once


@pytest.mark.parametrize('command', [('inbox',), ('claim', 'Paint the door', '--goal', 'It is green')])
def test_one_command_asks_a_silent_host_once(mixed, command):
    asked, outside = pathlib.Path(mixed.env['ASKED']), mixed.world.work
    for here, name in ((mixed.web, ()), (outside, ('--as', 'kiosk/ann', '--board', str(mixed.world.shared / 'notes.git')))):
        asked.write_text('', encoding='utf-8')
        mixed.run(here, *name, *command, env={**SILENT, 'TOMORROW': 'yes'}, code=3 if name and command[0] == 'claim' else 0)
        urls = asked.read_text(encoding='utf-8').split()
        assert urls and len(urls) == len(set(urls))


def test_the_history_shows_what_left_without_the_tool(mixed):
    mixed.file(mixed.vault, 'plan.md', PLAN)
    mixed.world.by_hand('web/ann', lambda f: message(f, 'web/ann', 'shop', 'News', PLAN))
    said = mixed.run(mixed.notes, tool='guard_rails', code=3)
    assert 'no-leaks: web/ann wrote backlog/docs/messages/' in said and 'a passage from plan.md in vault' in said and '1 breaches' in said
    for name, end in (('20260102-115900-web-abc124', '\r\n'), ('20260102-115900-web-abc125', '\r')):  # as an editor on Windows writes it
        mixed.world.by_hand('web/ann', lambda f: (message(f, 'web/ann', 'shop', 'News', name + PLAN, name=name), (
            f / c.MESSAGES / (name + '.md')).write_bytes((f / c.MESSAGES / (name + '.md')).read_bytes().replace(b'\n', end.encode()))))
    mixed.world.by_hand('web/ann', lambda f: (f / c.TASKS).mkdir() or (f / c.TASKS / 'task-1.md').write_text(
        THEIRS.replace('- [ ] #2', PLAN + '\n- [ ] #2')))
    assert mixed.run(mixed.notes, tool='guard_rails', code=3).count('a passage from plan.md in vault') == 4
    fresh = mixed.world.clone('notes', 'fresh')
    said = mixed.run(fresh, tool='guard_rails', code=3, env={'PUBLIC': 'notes shop vault', 'PRIVATE': 'web'})
    assert 'left web on the board as public' in said


@pytest.mark.parametrize('silent', [{}, SILENT])
def test_nobody_speaks_for_another_project_where_all_may_write(mixed, silent):
    place = ('--board', str(mixed.world.shared / 'notes.git'))
    mixed.run(mixed.web, '--as', 'bob', 'claim', 'Paint the door')
    ident = mixed.run(mixed.shop, *place, 'ask', 'web', 'Which colour?').partition('[')[2].partition(']')[0]
    before = mixed.board()
    for here, end in ((mixed.vault, 'a person corrects that'), (mixed.world.work, 'run this in a checkout of it'), (mixed.shop, 'corrects')):
        for command in (('release', 'Paint the door'), ('done', 'Paint the door'), ('seen', ident), ('inbox',), ('claim', 'Sand the door')):
            said = mixed.run(here, *place, '--as', 'web/bob', *command, env=silent, code=1)
            assert 'web is another project than this one' in said and end in said
    assert mixed.board() == before
    mixed.run(mixed.web, '--as', 'web/bob', 'release', 'Paint the door', env=silent)


def test_nobody_uses_the_number_of_another_project(both):
    place = ('--board', str(both.world.shared / 'desk.git'))
    number = re.search(r'You are (project-\w+)/', both.run(both.vault, *place, 'inbox'))[1]
    both.run(both.vault, *place, '--as', number + '/ann', 'inbox')
    for here in (both.web, both.world.work):
        assert 'the number of another project' in both.run(here, *place, '--as', number + '/ann', 'inbox', code=1)


# ---- a board for private matters
def test_a_board_in_a_private_project_is_for_that_project(mixed):
    said = mixed.run(mixed.vault, '--board', str(mixed.world.shared / 'vault.git'), 'init')
    assert 'Only these projects may use it' in said and '/vault' in said
    mixed.run(mixed.vault, 'claim', 'Paint', '--goal', PLAN)
    place = str(mixed.world.shared / 'vault.git')
    for here in (mixed.web, mixed.attic):
        assert 'is only for' in mixed.run(here, '--board', place, 'inbox', code=1)


def test_a_public_project_stays_out_of_private_matters_unless_it_is_named(mixed):
    place = str(mixed.world.shared / 'vault.git')
    mixed.run(mixed.vault, '--board', place, 'init', '--only-for', 'local/*')
    mixed.run(mixed.attic, '--board', place, 'inbox')
    assert 'everybody can read your repository' in mixed.run(mixed.web, '--board', place, 'inbox', code=1)
    known = c.repository(str(mixed.world.shared / 'web.git'))
    mixed.run(mixed.web, '--board', str(mixed.world.shared / 'attic.git'), 'init', '--only-for', known)
    mixed.run(mixed.web, 'claim', 'Paint', '--goal', PLAN)


def test_private_matters_are_never_kept_where_everybody_can_read(mixed):
    place = str(mixed.world.shared / 'shop.git')
    assert 'everybody can read this repository' in mixed.run(mixed.shop, '--board', place, 'init', '--only-for', 'local/*', code=3)
    place = str(mixed.world.shared / 'vault.git')
    mixed.run(mixed.vault, '--board', place, 'init')
    now_public = {'PUBLIC': 'vault', 'PRIVATE': ''}
    assert 'everybody can read its repository' in mixed.run(mixed.vault, '--board', place, 'claim', 'Paint', env=now_public, code=3)
    fresh = mixed.world.clone('vault', 'fresh')
    said = mixed.run(fresh, '--board', place, 'claim', 'Paint', env=now_public, code=3)
    assert 'everybody can read its repository' in said
    assert 'right-board' in mixed.run(fresh, '--board', place, tool='guard_rails', env=now_public, code=3)


def test_a_silent_host_does_not_keep_a_board_private(mixed):
    place, silent = str(mixed.world.shared / 'vault.git'), {'PUBLIC': '', 'PRIVATE': ''}
    mixed.run(mixed.vault, '--board', place, 'init')
    mixed.run(mixed.vault, '--board', place, 'claim', 'Paint', env=silent)
    said = mixed.run(mixed.vault, '--board', place, 'done', 'Paint', '--note', PLAN, env={**silent, 'STRANGERS': 'vault'}, code=3)
    assert 'its host does not say who can' in said
    assert 'does not say whether everybody can read it' in mixed.run(
        mixed.world.clone('vault', 'fresh'), '--board', place, 'claim', 'Sand', env=silent)


def test_private_terms_are_found_however_they_are_written(mixed):
    path = mixed.vault / 'private-terms.txt'
    mixed.file(mixed.vault, 'private-terms.txt', 'Operation Teacup\nsamovar\n')
    fine = ('tell', 'shop', 'We have samovars, and an operation')
    for code in ('utf-8', 'utf-8-sig', 'utf-16'):
        path.write_text('Operation Teacup\nsamovar\n', encoding=code)
        for text in ('It is operation\nteacup', 'A samovar-based one', 'The *Operation  Teacup*'):
            assert 'holds one of the private terms' in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', text, code=3)
        mixed.run(mixed.web, *fine)
    path.unlink()  # git still lists it, so it cannot be known what must not leave
    assert 'Nothing was sent. What is private here is not known' in mixed.run(mixed.web, *fine, '--text', 'One more', code=1)


def test_a_list_of_private_terms_can_hold_patterns(mixed):
    path = mixed.vault / c.TERMS
    mixed.file(mixed.vault, c.TERMS, '# ours\nBlue Heron\nre:\\bhx-\\d+\nre:^tea: \nCaf\u00e9 Nine\nzone:+0000\nauthor:.*@acme\\.example\nprivate:acme/x\n')
    for text in ('See HX-12', 'A BlueHeron', 'blue_heron again', 'First\nTea: now', 'At Cafe\u0301 nine'):
        assert 'holds one of the private terms' in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', text, code=3), text
    mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', 'Two blue herons, hx-a, green tea: 2 cups, private: no, zone:+0000')
    odd = [(s, 'line 2 is not a pattern') for s in ('re:(', 're:', 're:a{99999999999}')]
    for wrong, why in (*odd, ('Heron # a bird', 'line 2 has a comment')):
        path.write_text('Teacup\n%s\n' % wrong)
        said = mixed.run(mixed.web, 'tell', 'shop', 'Hello', code=1)
        assert why in said and 'Teacup' not in said and 'bird' not in said


def test_every_checkout_of_a_private_repository_counts(mixed):
    mixed.file(mixed.world.clone('vault', 'vault2'), 'plan.md', PLAN)
    for text in (PLAN, PLAN.replace(' ', '_'), PLAN.replace(' ', '* _')):
        assert 'a passage from plan.md in vault' in mixed.run(mixed.web, 'tell', 'shop', 'News', '--text', text, code=3)
    mixed.world.git(mixed.vault, 'worktree', 'add', '-q', '-b', 'more', '../vault3')
    mixed.file(mixed.world.work / 'vault3', 'private-terms.txt', 'samovar\n')
    assert 'one of the private terms' in mixed.run(mixed.web, 'tell', 'shop', 'A samovar', code=3)


@pytest.mark.parametrize('folder', ['work/web/.trees/a', 'home/trees/web'])
def test_a_worktree_somewhere_else_is_next_to_the_same_projects(mixed, folder):
    """Each agent of a swarm can have one, in the project or far from it.  Its main checkout has what git does not know."""
    mixed.file(mixed.vault, 'plan.md', PLAN)
    (mixed.web / '.git' / 'info' / 'exclude').write_text('.trees\n%s\n' % c.TERMS, encoding='utf-8')
    (mixed.web / c.TERMS).write_text('Red Heron\n', encoding='utf-8')
    here = mixed.world.work.parent / folder
    mixed.world.git(mixed.web, 'worktree', 'add', '-q', '-b', 'more', str(here))
    board = '--board', str(mixed.world.shared / 'notes.git')
    assert 'a passage from plan.md in vault' in mixed.run(here, *board, 'tell', 'shop', 'News', '--text', PLAN, code=3)
    assert 'private terms of web' in mixed.run(here, *board, 'tell', 'shop', 'The Red Heron ships', code=3)
    mixed.run(here, 'tell', 'shop', 'The kettle works')  # it finds the board too


def test_a_worktree_knows_the_boards_of_its_main_checkout(mixed):
    """What a private one holds stays private, also for an agent that never named it."""
    mixed.env['PRIVATE'] += ' desk'
    mixed.run(mixed.world.project('desk'), 'init', '--shared')
    (mixed.world.work / 'desk').rename(mixed.world.shared / 'moved')  # no longer next to the projects
    mixed.run(mixed.web, '--board', str(mixed.world.shared / 'desk.git'), 'tell', 'all', 'News', '--text', PLAN)
    here = mixed.world.work.parent / 'home' / 'web'
    mixed.world.git(mixed.web, 'worktree', 'add', '-q', '-b', 'more', str(here))
    mixed.run(mixed.shop, '--board', str(mixed.world.shared / 'desk.git'), 'tell', 'web', 'More', '--text', PLAN.replace('March', 'April'))
    said = mixed.run(here, '--board', 'notes', 'tell', 'shop', 'News', '--text', PLAN.replace('March', 'April'), code=3)
    assert 'it repeats what is on the board' in said


@pytest.mark.parametrize('text, found', [
    ('The _blue-lantern_ is late', 'blue-lantern'), ('See __Vault__', 'vault'), ('The _acme/payroll_ is late', 'acme/payroll'),
    ('Take ghcr.io/acme/payroll:3', 'acme/payroll'), ('It failed: https://ci.example.com/pipelines/github/acme/payroll/12', 'acme/payroll'),
    ('https://media.githubusercontent.com/media/kim/plans/main/a.png', 'kim/plans'), ('git@ssh.github.com:kim/plans.git', 'kim/plans'),
    ('https://maven.pkg.github.com/kim/plans', 'kim/plans'), ('docker.pkg.github.com/kim/plans/app:1', 'kim/plans'),
    ('https://raw.github.com/kim/plans/main/a.png', 'kim/plans'), ('https://redirect.github.com/kim/plans/issues/3', 'kim/plans'),
    ('https://uploads.github.com/repos/kim/plans/releases/3', 'kim/plans'), ('https://git.example.com/acme/payroll', 'acme/payroll'),
    ('It is in ~/src/git.example.com/acme/payroll', 'acme/payroll'), ('src="//cdn.example.com/gh/acme/payroll/a.js"', 'acme/payroll'),
    ('See https://ui.example.com/#/images/ghcr.io/acme/payroll', 'acme/payroll'), ('http://10.0.0.5/acme/payroll', 'acme/payroll'),
    ('File "/usr/lib/python3.12/site-packages/acme/http/request.py", line 3', ''), ('https://pypi.org/project/acme/5.1/', ''),
    ('https://github.com/acme/shop/blob/v1.2.0/src/acme/door.py', ''),
    ('Run npm i @acme/icons', ''), ('It is in src/acme/icons', ''), ('https://github.com/orgs/acme/projects/3', ''), ('Read https://cli.github.com/manual/gh_pr', ''),
    ('https://github.com/advisories/GHSA-abcd', ''), ('The lantern is blue', ''),
    ('It is on the branch fix-blue-lantern-door', 'blue-lantern'), ('Blue\u2011lantern is late', 'blue-lantern'), ('Blue Lantern', 'blue-lantern'),
    ('The blue\u061c-lantern is late', 'blue-lantern'), ('We paint blue-lanterns', ''), ('See blue-lantern-docs', ''),
    ('Version 2 came out on 2026-12-27, and the e2e-tests pass', ''), ('The e2e is late', 'e2e'),
    ('See messages/20260102-115900-vault-abc123.md', 'vault'), ('The file project-vault is there', 'vault'), ('See acme/shop-docs', '')])
def test_a_name_is_found_in_the_usual_ways_to_write_it_and_only_there(mixed, monkeypatch, text, found):
    mixed.world.project('blue-lantern')
    for name in ('2026', 'e2e'):
        mixed.world.project(name)
    mixed.world.git(mixed.world.project('blue-lantern-docs'), 'remote', 'set-url', 'origin', 'https://github.com/acme/blue-lantern-docs')
    mixed.world.git(mixed.shop, 'remote', 'set-url', 'origin', 'https://github.com/acme/shop')
    monkeypatch.chdir(mixed.web)
    monkeypatch.setattr(c, 'public', lambda name: dict.fromkeys(
        ('shop', 'web', 'notes', 'shop-docs', 'blue-lantern-docs'), True).get(name.rpartition('/')[2]))
    here = c.Here()
    board = types.SimpleNamespace(only_for=[], projects={}, me=c.Me('web', 'ann'), address=str(mixed.world.shared / 'notes.git'))
    hits = [why for _, why in c.private_in(here, board, [text])]
    assert found in hits[0] if found else not hits


@pytest.mark.parametrize('about', ['Checks your code, and lets you ignore the rules for one line.', PLAN, 'Use it with token=' + 'abc123def456ghi'])
def test_the_first_line_of_a_readme_is_left_out_if_it_cannot_be_on_a_board(mixed, about):
    mixed.file(mixed.vault, 'plan.md', PLAN)
    mixed.env['PUBLIC'] += ' lint'
    mixed.run(mixed.world.project('lint', about), 'inbox')
    assert 'project-lint' in mixed.board() and about not in mixed.board()
    assert 'no breach' in mixed.run(mixed.notes, tool='guard_rails')


def test_the_first_line_of_a_readme_never_goes_around_the_check(mixed):
    mixed.file(mixed.vault, 'plan.md', PLAN)
    mixed.env['PUBLIC'] += ' lint-1 lint-2 lint-3'
    one, two, three = (mixed.world.project('lint-%d' % n, PLAN) for n in (1, 2, 3))
    mixed.run(one, 'project', '--wake', 'Knock twice')
    mixed.run(two, 'inbox')
    (two / 'openwiki').mkdir()
    mixed.file(two, c.WIKI, 'Hello')
    mixed.run(two, 'tell', 'shop', 'We have a wiki now')
    mixed.run(three, '--publish', 'tell', 'shop', 'Your person saw only this')
    for text in ('Knock twice', 'wiki: "%s"' % c.WIKI, 'Your person saw only this'):
        assert text in mixed.board()
    assert 'second spout' not in mixed.board()


def test_a_project_shows_nothing_on_a_private_board_that_a_stranger_can_read(mixed):
    mixed.env['PRIVATE'] = ''
    plaza = mixed.world.project('plaza')
    mixed.run(plaza, 'init', '--only-for', 'local/*')
    before = mixed.world.git(plaza, 'ls-remote')
    said = mixed.run(mixed.vault, '--board', 'plaza', 'inbox', env={'STRANGERS': 'plaza'}, code=3)
    assert 'its host does not say who can' in said and mixed.world.git(plaza, 'ls-remote') == before


def test_a_person_can_say_that_a_project_is_public(mixed):
    words = ('tell', 'shop', 'Look', '--text', PLAN)
    mixed.file(mixed.attic, 'plan.md', PLAN)
    mixed.run(mixed.attic, *words, code=3)
    mixed.run(mixed.attic, 'project', '--public')
    assert 'in attic, which is private or not known to be public' in mixed.run(mixed.web, *words, code=3)  # others do not know it
    mixed.run(mixed.attic, *words)


# ---- several boards: one that everybody can read, and one that only the projects here can
def with_both(world):
    mixed = Mixed(world)
    mixed.env['PRIVATE'] += ' desk'
    mixed.run(mixed.world.project('desk'), 'init', '--shared')
    for here in (mixed.shop, mixed.web, mixed.vault):
        mixed.run(here, '--board', str(mixed.world.shared / 'desk.git'), 'inbox')
    return mixed


@pytest.fixture
def both(stage):
    return stage.start('both', with_both)


def on(both, name):
    return both.world.git(both.world.shared / name, 'log', '-p', '--format=%an %B', 'agent-board')


def test_what_is_on_a_board_may_be_said_there_once_more(both):
    both.world.project('blue-lantern')
    both.run(both.vault, '--publish', '--board', 'desk', 'add', 'Say how the site calls blue-lantern', '--goal', 'There is a page')
    question = both.run(both.vault, '--publish', '--board', 'desk', 'ask', 'web', 'How does the site call blue-lantern?').partition('[')[2][:6]
    both.run(both.shop, 'wait', 'Say how the site calls blue-lantern')
    both.run(both.web, 'reply', question, '--text', 'Over HTTP.')
    both.run(both.web, 'next')
    both.run(both.web, 'done', 'Say how the site calls blue-lantern', '--note', 'See docs/calls.md')
    both.run(both.shop, 'tell', 'web', 'We paint the door in March')
    both.run(both.vault, 'ask', 'web', 'We paint the door in March')
    assert 'no breach' in both.run(both.shop, '--board', 'desk', tool='guard_rails')
    both.run(both.shop, 'ask', 'web', 'Is blue-lantern ready?', code=3)


def test_what_is_new_goes_where_the_fewest_can_read(both):
    before = on(both, 'notes.git')
    said = both.run(both.web, 'tell', 'shop', 'We have new brushes')
    assert 'desk.git' in said and 'new brushes' in on(both, 'desk.git')
    both.run(both.web, 'claim', 'Paint the door')
    assert on(both, 'notes.git') == before
    said = both.run(both.web, '--board', 'notes', 'tell', 'shop', 'Version 2 is out')
    assert 'Everybody can read it' in said and 'Version 2 is out' in on(both, 'notes.git')
    said = both.run(both.shop, 'inbox')
    assert 'new brushes' in said and 'Version 2 is out' in said


def test_nothing_goes_to_a_board_that_more_can_read_unasked(both):
    """Also if whoever it is for is only there.  The check knows words and no facts, so the agent has to choose such a board itself."""
    both.env['PUBLIC'] += ' hall'
    both.run(both.world.project('hall'), 'inbox')
    both.world.by_hand('desk/person', lambda f: (f / c.PROJECTS / 'hall.md').unlink(), 'desk')
    before, name = (on(both, 'notes.git'), on(both, 'desk.git')), 'hall'
    said = both.run(both.web, 'tell', name, 'We have new brushes', code=1)
    assert 'Nothing was sent' in said and 'Everybody can read it' in said and (on(both, 'notes.git'), on(both, 'desk.git')) == before
    both.run(both.web, '--board', 'notes', 'tell', name, 'We have new brushes')
    assert 'new brushes' in on(both, 'notes.git')
    both.run(both.web, 'tell', name, 'We have new nails', env={'COORDINATOR_BOARD': str(both.world.shared / 'notes.git')})  # a person chose it


def test_nothing_goes_to_a_wider_private_board_unasked(private):
    private.env['PRIVATE'] += ' many hall'
    private.run(private.world.project('many'), 'init', '--only-for', 'local/*')
    for here in (private.attic, private.world.project('hall')):
        private.run(here, '--board', str(private.world.shared / 'many.git'), 'inbox')
    assert 'more can read the board at' in private.run(private.attic, 'tell', 'hall', 'We sell the attic', code=1)
    private.run(private.attic, '--board', 'many', 'tell', 'hall', 'We sell the attic')
    assert 'lab.git' in private.run(private.attic, 'tell', 'lab', 'We sell the attic')  # no more can read that than another one


def test_an_agent_says_which_of_two_private_boards_it_means_with_work_that_both_have(private):
    for name in ('lab', 'mill'):
        private.run(private.world.work / name, 'add', 'Paint the door', '--goal', 'It is green')
    said = private.run(private.attic, 'claim', 'Paint the door', '--note', 'The customer pays late', code=1)
    assert 'Say which one you mean' in said and 'lab.git' in said and 'mill.git' in said
    private.run(private.attic, '--board', 'mill', 'claim', 'Paint the door', '--note', 'The customer pays late')
    private.run(private.attic, 'done', 'Paint the door', '--note', 'It is dry')
    assert 'It is dry' in on(private, 'mill.git') and 'pays late' not in on(private, 'lab.git')


def test_an_agent_says_which_private_board_it_means_although_the_usual_one_is_public(private):
    """The usual board is one that this project only reads."""
    for command in ('add', 'Raise the price', '--goal', 'It is nine coins'), ('tell', 'all', 'We raise the price'):
        said = private.run(private.attic, *command, code=1, env={'COORDINATOR_BOARD': str(private.world.shared / 'notes.git')})
        assert 'Say which one you mean' in said


def test_an_agent_says_which_private_board_should_know_something_new_about_its_project(private):
    assert 'There are several boards' in private.run(private.attic, 'project', '--wake', 'Ring the bell twice', code=1)
    private.run(private.attic, '--board', 'mill', 'project', '--wake', 'Ring the bell twice')
    assert 'Ring the bell' in on(private, 'mill.git') and 'Ring the bell' not in on(private, 'lab.git')


def test_nothing_goes_unasked_to_a_board_whose_host_does_not_say_who_can_read_it(both):
    """Perhaps everybody can."""
    late, hall = both.world.project('late', folder='attic/late'), both.world.project('hall')
    both.env['PUBLIC'] += ' late'
    assert 'it only reads there' in both.run(hall, 'init', '--shared', code=3)
    both.run(late, '--board', str(both.world.shared / 'hall.git'), 'init')
    assert 'it only reads there' in both.run(both.vault, '--board', str(both.world.shared / 'hall.git'), 'claim', 'Paint', code=3)
    both.run(late, '--board', str(both.world.shared / 'hall.git'), 'inbox')
    both.run(both.web, '--board', str(both.world.shared / 'hall.git'), 'inbox')
    said = both.run(both.web, 'tell', 'late', 'We have new brushes', code=1)
    assert 'more may be able to read the board at' in said and 'hall.git' in said


@pytest.mark.parametrize('usual', [None, 'desk'])
def test_work_that_two_boards_have_does_not_go_to_the_wider_one_unasked(both, usual):
    """A goal or a note can say more than the title."""
    if usual:
        both.env['COORDINATOR_BOARD'] = str(both.world.shared / 'desk.git')
    both.run(both.web, '--board', 'desk', 'claim', 'Paint the door')
    both.run(both.shop, '--board', 'notes', 'wait', 'Paint the door')
    both.run(both.web, 'done', 'Paint the door', '--note', 'It is dry')
    for command in (('done', 'Paint the door', '--note', 'The big customer paid'), (
            'claim', 'Paint the door', '--again', '--goal', 'The big customer likes it')):
        said = both.run(both.web, *command, code=1)
        assert 'Several boards have this work, and more can read the board at' in said and 'notes.git' in said
    assert 'big customer' not in on(both, 'notes.git')
    both.run(both.web, '--board', 'notes', 'claim', 'Paint the door')
    both.run(both.web, 'done', 'Paint the door', '--note', 'It is still dry')  # it holds this one


def test_a_project_says_something_new_about_itself_on_one_board(both):
    """How it is woken can be something that not everybody should know."""
    before = on(both, 'notes.git')
    said = both.run(both.web, 'project', '--wake', 'Ring the bell twice')
    assert 'desk.git' in said and 'Ring the bell' in on(both, 'desk.git') and on(both, 'notes.git') == before
    assert 'Your other boards say what they said before' in said


def test_nothing_is_copied_from_a_private_board_to_a_public_one(both):
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'all', 'News from us', '--text', PLAN)
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'web', 'The spout is made of tin')
    assert 'second spout' in both.run(both.web, 'inbox')
    before = on(both, 'notes.git')
    for text in ('They say that the price stays at nine coins until the summer', 'Listen: the spout is made of tin!'):
        said = both.run(both.web, '--board', 'notes', 'tell', 'shop', 'News', '--text', text, code=3)
        assert 'it repeats what is on the board at' in said and 'desk.git' in said
    assert on(both, 'notes.git') == before
    both.run(both.web, '--board', 'desk', 'tell', 'shop', 'News', '--text', PLAN)  # on the same board it is no news to anybody
    both.run(both.web, '--board', 'notes', 'tell', 'shop', 'A long title about nothing much', '--text', 'The spout.')


def test_a_public_project_may_repeat_its_own_words(both):
    both.run(both.web, 'tell', 'shop', 'Our version 2 drops two old options')
    both.run(both.web, '--board', 'notes', 'tell', 'shop', 'Our version 2 drops two old options')
    both.run(both.shop, '--board', 'notes', 'tell', 'web', 'I read: our version 2 drops two old options', code=3)


def test_an_answer_does_not_make_a_question_the_words_of_others(both):
    """Nor does the news that somebody finished the work that this project planned."""
    asked, planned = 'Which colour do we use for the old door?', 'Paint the old door at the back of the house green'
    ident = both.run(both.shop, '--board', 'desk', 'ask', 'all', asked).partition('[')[2].partition(']')[0]
    both.run(both.shop, '--board', 'desk', 'add', planned, '--goal', 'It is so')
    both.run(both.shop, '--board', 'desk', 'wait', planned)
    both.run(both.web, '--board', 'desk', 'reply', ident)
    both.run(both.web, '--board', 'desk', 'claim', planned)
    both.run(both.web, '--board', 'desk', 'done', planned, '--note', 'It is')
    both.run(both.shop, '--board', 'notes', 'tell', 'web', asked)
    both.run(both.shop, '--board', 'notes', 'tell', 'web', planned)
    assert 'no breach' in both.run(both.shop, '--board', 'notes', tool='guard_rails')


def test_what_a_project_says_first_in_public_can_be_its_note_in_private(both):
    both.run(both.shop, '--board', 'desk', 'claim', 'Mend the kettle', '--goal', 'It holds water')
    both.run(both.shop, '--board', 'notes', 'tell', 'all', PLAN[:150])
    time.sleep(1.1)  # a history knows only whole seconds
    both.run(both.shop, '--board', 'desk', 'done', 'Mend the kettle', '--note', PLAN[:150])
    assert 'no breach' in both.run(both.web, '--board', 'notes', tool='guard_rails')


def test_what_a_project_notes_first_in_private_is_not_for_everybody(both):
    both.run(both.shop, '--board', 'desk', 'add', 'Mend the kettle', '--goal', PLAN[:150])
    both.world.env['GIT_COMMITTER_DATE'] = c.stamp(c.now() + datetime.timedelta(minutes=2))
    both.world.by_hand('shop/ann', lambda f: message(f, 'shop/ann', 'web', 'News', PLAN[:150]))
    del both.world.env['GIT_COMMITTER_DATE']
    assert 'no-leaks' in both.run(both.shop, '--board', 'notes', tool='guard_rails', code=3)


def test_the_list_of_what_was_read_is_no_text_that_somebody_wrote():
    ids = ['125fd30037-3342be', 'a25fd30037-3342be', '125fd30037-3342be/ann', 'a25fd30037-3342be/ann', 'a25fd30037-3342be/0nn']
    assert c.texts_in('seen/web.yaml', c.dumps({'seen': ids})) == c.texts_in('seen/web.yaml', c.dumps({'seen': []})) == []
    assert c.texts_in('seen/web.yaml', 'seen: [a25fd30037-3342be, the kettle]\n')


def test_only_the_same_project_may_repeat_its_words_not_one_of_that_name():
    known, plan = 'github.com/acme/web', 'We drop the old options in March'
    said = {c.MESSAGES + 'm.md': c.page({'type': 'notice', 'title': plan, 'generated': {'by': 'web/ann', 'at': '2026-01-02T12:00:00Z'}, 'to': 'all'})}
    for owner, name, found in ((known, 'web', False), ('github.com/other/web', 'web', True), (known, 'acme-web', True)):
        other = types.SimpleNamespace(openness=lambda: c.SHARED, broken=None, files=said, place=('desk', 'b'), messages={}, work={}, projects={
            name: {'repository': owner, 'public': 'yes'}}, first=lambda runs, _: dict.fromkeys(runs, c.moment('2026-01-02T12:00:00Z')),
            address='/srv/desk', here=types.SimpleNamespace(top='', public=dict))
        board = types.SimpleNamespace(only_for=[], others=[other], me=c.Me('web', 'x', known, public=True), projects={}, address='/srv/notes')
        assert bool(c.copied(board, [plan])) == found
        assert not c.copied(board, [plan], {plan: c.moment('2026-01-02T11:00:00Z')})  # it was said here before it was said there


def test_a_board_that_is_closed_now_does_not_send_new_text_to_a_wider_one(both):
    """A public project was let in by name, and then its person, or somebody else, took it off again."""
    small = both.world.project('small')
    both.env['PRIVATE'] += ' small'
    both.run(small, 'init', '--only-for', c.repository(str(both.world.shared / 'shop.git')), '--only-for', 'local/*/small')
    both.run(both.shop, '--board', str(both.world.shared / 'small.git'), 'tell', 'small', 'Hello')
    by_hand(both.world, 'small', 'small/kim', lambda f: (f / 'board.yaml').write_text(re.sub(
        r'(?m)^only-for:.*$', 'only-for: ["local/*/small"]', (f / 'board.yaml').read_text())))
    both.run(both.shop, 'claim', 'Paint the door', code=1)
    for command in (('tell', 'web', PLAN), ('claim', 'Paint the door', '--goal', PLAN), ('project', '--about', PLAN)):
        assert 'is only for' in both.run(both.shop, *command, code=1)
    assert 'small.git' in both.run(both.shop, 'inbox') and PLAN not in on(both, 'desk.git') + on(both, 'notes.git')
    assert not both.run(both.shop, 'inbox', '--quiet')
    both.run(both.shop, '--board', 'desk', 'tell', 'web', PLAN)


def test_a_yes_for_one_board_puts_a_name_on_no_other(both):
    ids = [re.search(r'\[(\w+)\]', both.run(both.shop, '--board', board, 'tell', 'all', 'The sign is new'))[1] for board in ('notes', 'desk')]
    both.run(both.vault, '--publish', '--board', 'desk', '--as', 'spout/kim', 'seen', *ids, code=1)
    assert 'spout' in on(both, 'desk.git') and 'spout' not in on(both, 'notes.git')


def test_a_project_gets_what_was_sent_to_its_number(both):
    late = both.world.project('late')
    both.env['PRIVATE'] += ' late'
    number = re.search(r'You are (project-\w+)/', both.run(late, '--board', 'desk', 'inbox'))[1]
    ident = re.search(r'\[(\w+)\]', both.run(both.shop, '--board', 'desk', 'ask', number, 'Which door do you paint?'))[1]
    both.env.update(PUBLIC=both.env['PUBLIC'] + ' late', PRIVATE='vault desk')
    assert 'Which door' in both.run(late, 'inbox', env={'TOMORROW': '1'})
    both.run(late, 'reply', ident, '--text', 'The blue one.', env={'TOMORROW': '1'})
    assert 'The blue one' in both.run(both.shop, 'inbox')


def test_planned_work_that_somebody_holds_on_another_board_is_not_free(both):
    both.run(both.shop, 'claim', 'Paint the door')
    both.run(both.notes, '--board', 'notes', 'add', 'Paint the door', '--goal', 'It is green')
    assert 'No planned work is free' in both.run(both.web, 'next', code=3)
    both.run(both.shop, 'release', 'Paint the door')
    assert 'YOUR WORK: Paint the door' in both.run(both.web, 'next')


def test_whoever_takes_work_hears_that_another_board_is_out_of_reach(both):
    both.run(both.notes, '--board', 'notes', 'add', 'Paint the door', '--goal', 'It is green')
    (both.world.shared / 'desk.git').rename(both.world.shared / 'away.git')
    assert 'desk.git' in both.run(both.web, 'claim', 'Paint the door')


def test_a_person_agrees_to_one_board(both):
    before = on(both, 'notes.git'), on(both, 'desk.git')
    assert 'Say which one, with --board' in both.run(both.vault, '--publish', 'tell', 'all', PLAN, code=1)
    (both.world.shared / 'more').mkdir()
    both.world.git(both.world.shared, 'clone', '-q', '--bare', 'desk.git', 'more/notes.git')
    both.run(both.vault, '--board', str(both.world.shared / 'more' / 'notes.git'), 'inbox')
    assert 'More than one board has that name' in both.run(both.vault, '--publish', '--board', 'notes', 'tell', 'all', PLAN, code=1)
    assert before == (on(both, 'notes.git'), on(both, 'desk.git'))


def test_a_private_board_out_of_reach_stops_what_goes_to_another_one(mixed):
    for name in ('lab', 'mill'):
        mixed.run(mixed.world.project(name), 'init', '--only-for', 'local/*', '--only-for', name)
    lab, mill = (str(mixed.world.shared / (name + '.git')) for name in ('lab', 'mill'))
    for place in (lab, mill):
        mixed.run(mixed.vault, '--board', place, 'claim', 'Paint')
        mixed.run(mixed.vault, '--board', place, 'done', 'Paint')
    (mixed.world.shared / 'lab.git').rename(mixed.world.shared / 'gone.git')
    said = mixed.run(mixed.vault, '--board', mill, 'claim', 'Hang the sign', code=1)
    assert 'Nothing was sent. It cannot be compared with another board' in said


def with_private(world):
    mixed = Mixed(world)
    mixed.env['PRIVATE'] += ' lab mill'
    for name in ('lab', 'mill'):
        mixed.run(mixed.world.project(name), 'init', '--only-for', 'local/*/' + name, '--only-for', 'local/*/attic')
        mixed.run(mixed.attic, '--board', str(mixed.world.shared / (name + '.git')), 'inbox')
    return mixed


@pytest.fixture
def private(stage):
    """Two private boards: attic may use both, and nobody else both of them.  The repository vault has nothing to do with either."""
    return stage.start('private', with_private)


def by_hand(world, board, author, change):
    """A step on another board than notes without the tool, a minute from now."""
    here = world.work.parent / ('by-hand-on-' + board)  # not next to the projects
    world.git(world.work, 'clone', '-q', '-b', 'agent-board', str(world.shared / (board + '.git')), str(here))
    change(here)
    world.git(here, 'add', '-A')
    world.env['GIT_COMMITTER_DATE'] = c.stamp(c.now() + c.datetime.timedelta(minutes=1))
    world.git(here, 'commit', '-qm', 'by hand', '--author', author + ' <agent@localhost>')
    del world.env['GIT_COMMITTER_DATE']
    world.git(here, 'push', '-q')


def test_nothing_goes_from_one_private_board_to_another_that_is_for_others(private):
    private.run(private.attic, '--board', 'lab', 'tell', 'lab', 'News', '--text', PLAN)
    private.run(private.attic, '--board', 'lab', 'add', 'Give the kettle a second spout', '--goal', 'It pours')
    for text in (PLAN, 'Give the kettle a second spout'):
        said = private.run(private.attic, '--board', 'mill', 'tell', 'mill', 'News', '--text', text, code=3)
        assert 'it repeats what is on the board at' in said and 'lab.git' in said
    by_hand(private.world, 'mill', 'attic/ann', lambda f: message(f, 'attic/ann', 'mill', 'News', PLAN))
    by_hand_on_mill = private.run(private.attic, '--board', 'mill', tool='guard_rails', code=3)
    assert 'no-leaks: attic/ann wrote' in by_hand_on_mill and 'it repeats what is on the board at' in by_hand_on_mill
    assert '1 breaches' in by_hand_on_mill
    assert 'no breach' in private.run(private.attic, '--board', 'lab', tool='guard_rails')  # it was said there first


def test_a_private_board_gets_nothing_from_repositories_that_it_is_not_for(private):
    private.file(private.vault, 'plan.md', PLAN)
    private.file(private.vault, c.TERMS, 'Blue Heron')
    private.file(private.world.work / 'lab', 'plan.md', 'The lab moves to the second floor in April, next to the stairs.')
    private.file(private.world.work / 'lab', c.TERMS, 'Red Heron')
    lab = ('--board', 'lab', 'tell', 'lab')
    private.run(private.attic, *lab, 'Red Heron', '--text', 'The lab moves to the second floor in April, next to the stairs.')
    for text, why in ((PLAN, 'a passage from plan.md in vault'), ('Blue Heron is out', 'one of the private terms of vault'), (
            'Ask the vault', 'it names vault'), ('See https://github.com/acme/vault', 'it names github.com/acme/vault')):
        assert why in private.run(private.attic, *lab, 'News', '--text', text, code=3)
    by_hand(private.world, 'lab', 'attic/ann', lambda f: message(
        f, 'attic/ann', 'lab', 'News', PLAN + ' Blue Heron is out: https://github.com/acme/vault'))
    said = private.run(private.attic, '--board', 'lab', tool='guard_rails', code=3)
    assert 'a passage from plan.md in vault' in said and 'one of the private terms of vault' in said
    assert 'it names github.com/acme/vault' in said
    assert 'it names vault' in said and '4 breaches' in said
    private.file(private.vault, c.TERMS, 're:(')
    assert 'What is private here is not known' in private.run(private.attic, *lab, 'Hello', code=1)


def test_a_project_let_in_by_its_name_may_write_its_own_matters(private):
    private.file(private.vault, 'plan.md', PLAN)
    place = ('--board', str(private.world.shared / 'pit.git'))
    private.run(private.world.project('pit'), 'init', '--only-for', 'local/*/pit', '--only-for', 'cellar')
    private.run(private.vault, *place, '--as', 'cellar/ann', 'tell', 'pit', 'News', '--text', PLAN)
    assert 'no breach' in private.run(private.vault, *place, tool='guard_rails')
    assert 'a passage from plan.md in vault' in private.run(private.world.work / 'pit', *place, tool='guard_rails', code=3)


def test_a_name_is_stopped_outside_of_a_checkout_too(private):
    place = ('--board', str(private.world.shared / 'pit.git'))
    private.run(private.world.project('pit'), 'init', '--only-for', 'local/*/pit', '--only-for', 'cellar')
    said = private.run(private.world.work, *place, '--as', 'cellar/ann', 'tell', 'pit', 'Ask the vault', code=3)
    assert 'it names vault' in said


def test_a_private_board_asks_its_host_anew_once_for_each_command(mixed):
    place, asked = ('--board', str(mixed.world.shared / 'vault.git')), pathlib.Path(mixed.env['ASKED'])
    mixed.run(mixed.vault, *place, 'init')
    for command in (['claim', 'Paint'], ['done', 'Paint']):
        asked.write_text('', encoding='utf-8')
        mixed.run(mixed.vault, *place, *command)
        assert [url.rpartition('/')[2] for url in asked.read_text(encoding='utf-8').split()].count('vault') == 1


def test_a_private_project_does_not_join_a_board_that_everybody_may_be_able_to_read(mixed):
    late = mixed.world.project('late')
    before = mixed.board()
    said = mixed.run(late, 'inbox', env=SILENT)
    assert 'Nothing is new' in said and 'is new there' not in said and mixed.board() == before


def test_planning_a_task_of_somebody_unknown_does_not_make_its_title_ones_own(both):
    title = 'Give the kettle a second spout'
    by_hand(both.world, 'desk', 'kim', lambda f: ((f / c.TASKS).mkdir(parents=True, exist_ok=True), (
        f / c.TASKS / 'task-7 - Spout.md').write_text(c.page({'id': 'task-7', 'title': title, 'status': 'To Do', 'created_date': '2026-01-02'}))))
    both.run(both.web, '--board', 'desk', 'add', title, '--goal', 'It does not drip')
    assert 'it repeats what is on the board at' in both.run(both.web, '--board', 'notes', 'tell', 'shop', title, code=3)


def test_planning_a_task_anew_does_not_make_its_title_ones_own(both):
    title = 'Give the kettle a second spout'
    both.run(both.vault, '--publish', '--board', 'desk', 'add', title, '--goal', 'It pours on both sides')
    both.run(both.web, '--board', 'desk', 'add', title, '--goal', 'It does not drip')
    assert 'it repeats what is on the board at' in both.run(both.web, '--board', 'notes', 'tell', 'shop', title, code=3)


def test_taking_a_task_does_not_make_its_words_ones_own(both):
    title, goal, note = 'Give the kettle a second spout', 'It pours on both sides at once', 'The tin comes from the smith next door'
    both.run(both.vault, '--publish', '--board', 'desk', 'add', title, '--goal', goal, '--goal', 'The price is nine', '--note', note)
    both.run(both.web, 'next')
    for text in (title, goal, note):
        assert 'it repeats what is on the board at' in both.run(both.web, '--board', 'notes', 'tell', 'shop', 'News', '--text', text, code=3)


def test_no_part_of_a_private_board_is_copied(both):
    texts = ['The %s of the kettle is made of tin from the hills' % part for part in ('spout', 'lid', 'handle', 'base')]
    number = c.numbered(c.repository(str(both.world.shared / 'vault.git')))
    desk = both.world.clone('desk', 'by-hand-on-desk')
    both.world.git(desk, 'checkout', '-q', 'agent-board')
    (desk / c.TASKS).mkdir(parents=True, exist_ok=True)
    (desk / c.TASKS / 'task-7 - Spring.md').write_text(c.page(
        {'id': 'TASK-7', 'title': 'Spring', 'status': 'To Do', 'created_date': '2026-01-02 15:04'}, '## Description\n\n' + texts[0]))
    (desk / c.PROJECTS / (number + '.md')).write_text(c.project_file(number, {'about': texts[1], 'wake': texts[2]}))
    message(desk, number + '/ann', 'all', 'News', 'See there.', sources=[{'resource': texts[3], 'author': 'human:Kim'}])
    both.world.git(desk, 'add', '-A')
    both.world.git(desk, 'commit', '-qm', 'by hand')
    both.world.git(desk, 'push', '-q')
    for text in texts:
        assert 'it repeats what is on the board at' in both.run(both.web, '--board', 'notes', 'tell', 'shop', 'News', '--text', text, code=3)


@pytest.mark.parametrize('folder, status, more', [
    (c.COMPLETED, 'Done', ''), (c.ARCHIVED, 'To Do', ''), (c.TASKS, 'Review', ''), (c.TASKS, 'To Do', 'note: a colon: and no quotes\n')])
def test_what_a_person_cleared_away_or_changed_is_not_copied_either(both, folder, status, more):
    text, short = 'The spout of the kettle is made of tin from the hills', 'Tin from the northern hills'
    desk = both.world.clone('desk', 'by-hand-on-desk')
    both.world.git(desk, 'checkout', '-q', 'agent-board')

    def write(name, text):
        (desk / name).parent.mkdir(parents=True, exist_ok=True)
        (desk / name).write_text(text, encoding='utf-8')
        both.world.git(desk, 'add', '-A')
        both.world.git(desk, 'commit', '-qm', 'by hand', '--author', 'desk/kim <agent@localhost>')
        both.world.git(desk, 'push', '-q')
    task = c.page({'id': 'TASK-7', 'title': 'Spring', 'status': 'To Do', 'created_date': '2026-01-02 15:04'},
                  '## Acceptance Criteria\n- [ ] #1 %s\n\n## Description\n\n%s' % (short, text))
    write(c.TASKS + 'task-7 - Spring.md', task)
    for said in (text, short):
        both.world.by_hand('shop/ann', lambda f, said=said: message(f, 'shop/ann', 'web', 'News', 'I heard: ' + said, name='20260102-115900-web-abc%03d' % len(said)))
    (desk / c.TASKS / 'task-7 - Spring.md').unlink()
    write(folder + 'task-7 - Spring.md', task.replace('"To Do"', c.scalar(status)).replace('---\n', '---\n' + more, 1))
    for said in (text, short):
        assert 'it repeats what is on the board at' in both.run(
            both.web, '--board', 'notes', 'tell', 'shop', 'News', '--text', 'So: ' + said, code=3)
    assert both.run(both.web, '--board', 'notes', tool='guard_rails', code=3).count('it repeats what is on the board at') == 2


def test_what_was_public_first_is_no_secret_once_it_is_on_a_private_board(both):
    both.world.env['GIT_COMMITTER_DATE'] = c.stamp(c.now() - datetime.timedelta(minutes=2))
    both.world.by_hand('shop/ann', lambda f: message(f, 'shop/ann', 'web', 'News', PLAN))
    del both.world.env['GIT_COMMITTER_DATE']
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'all', 'They say this', '--text', PLAN)
    assert 'no breach' in both.run(both.web, '--board', 'notes', tool='guard_rails')


def test_the_signs_that_a_tool_puts_into_a_file_are_no_words():
    marks = '<!-- SECTION:DESCRIPTION:END -->\n\n## Implementation Plan\n\n<!-- SECTION:PLAN:BEGIN -->'
    assert c.tokens(marks) == ['implementation', 'plan']


def test_a_yes_for_one_board_is_none_for_another(both):
    assert 'agreed to one board' in both.run(both.vault, '--publish', 'project', '--about', PLAN, code=1)
    before = on(both, 'notes.git')
    said = both.run(both.vault, 'project', '--about', PLAN, code=3)
    assert 'desk.git' in said and 'second spout' not in on(both, 'desk.git')
    both.run(both.vault, '--publish', '--board', 'desk', 'project', '--about', PLAN)
    assert 'second spout' in on(both, 'desk.git') and on(both, 'notes.git') == before


def test_a_name_that_somebody_makes_up_is_a_text_too(both):
    place = str(both.world.shared / 'plaza.git')
    both.env['PUBLIC'] += ' plaza'
    assert 'Nothing was sent' in both.run(both.vault, '--as', 'operation-teacup/kim', '--board', place, 'init', code=3)
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'web', 'News', '--text', PLAN)
    both.run(both.web, '--board', 'notes', 'claim', 'Paint the door')
    both.run(both.web, '--board', 'notes', 'handover', 'Paint the door', '--to', 'shop/the-kettle-gets-a-second-spout-in-march', code=3)
    both.run(both.web, '--board', 'notes', 'handover', 'Paint the door', '--to', 'shop')


def test_a_public_board_may_be_copied_to_a_private_one(both):
    both.run(both.shop, '--board', 'notes', 'tell', 'web', 'Our version 2 drops two old options')
    both.run(both.web, '--board', 'desk', 'tell', 'shop', 'I read: our version 2 drops two old options')


def test_nothing_is_sent_while_the_private_board_cannot_be_compared(both):
    (both.world.shared / 'desk.git').rename(both.world.shared / 'gone.git')
    said = both.run(both.web, '--board', 'notes', 'tell', 'shop', 'Version 2 is out', code=1)
    assert 'cannot be compared' in said and 'Version 2 is out' not in on(both, 'notes.git')


def test_a_private_project_leaves_no_trace_on_a_public_board(both):
    late, desk = both.world.project('late'), str(both.world.shared / 'desk.git')
    both.env['PRIVATE'] += ' late'
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'all', 'We have new brushes')
    before = on(both, 'desk.git')
    assert 'We have new brushes' in both.run(late, '--as', 'the-second-teacup', '--board', desk, 'inbox')
    assert on(both, 'desk.git') == before  # a name that somebody chose is a text
    both.run(late, '--board', desk, 'inbox')
    assert 'project-' in on(both, 'desk.git').replace(before, '')
    before = on(both, 'notes.git')
    said = both.run(both.vault, 'inbox')
    assert 'Nothing is new' in said and 'notes.git' in both.run(both.vault, 'status') and on(both, 'notes.git') == before


def test_a_copy_that_was_made_by_hand_is_found(both):
    both.run(both.vault, '--publish', '--board', 'desk', 'tell', 'all', 'News from us', '--text', PLAN)
    both.world.by_hand('shop/ann', lambda f: message(f, 'shop/ann', 'web', 'News', 'So the kettle gets a second spout in March, and more'))
    said = both.run(both.web, tool='guard_rails', code=3)
    assert said.count('no-leaks') == 1 and 'shop/ann wrote backlog/docs/messages/' in said and 'it repeats what is on the board at' in said


def test_a_private_board_that_became_public_stops_everybody(both):
    tomorrow = {'PUBLIC': 'shop web notes desk', 'PRIVATE': 'vault', 'TOMORROW': 'yes'}
    said = both.run(both.web, 'tell', 'shop', 'Hello', env=tomorrow, code=3)
    assert 'was for any project, and now it is for any project, and everybody can read it' in said


def test_a_host_that_does_not_say_is_tried_as_a_stranger(monkeypatch):
    asked: list = []
    monkeypatch.setattr(c, 'stranger', lambda url: asked.append(url) or True)
    for address in ('git@git.example.com:Acme/Notes.git', 'https://me:pw' + '@git.example.com:8443/acme/notes', 'git://git.example.com/notes'):
        assert c.readable_by_all(address)
    assert not c.readable_by_all('/srv/notes.git')
    assert asked == ['https://git.example.com/Acme/Notes.git', 'https://git.example.com:8443/acme/notes', 'git://git.example.com/notes']


class NeedsLogin(http.server.BaseHTTPRequestHandler):
    """A git host with one repository for everybody, open, and one only for kim."""

    def do_GET(self):
        login = 'Basic ' + base64.b64encode(b'kim:kettle').decode()
        if 'open' not in self.path and self.headers.get('Authorization') != login:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="notes"')
            self.send_header('Content-Length', '0')
            return self.end_headers()
        ref = b'%s refs/heads/main\0 \n' % (b'a' * 40)
        body = b'001e# service=git-upload-pack\n0000%04x%s0000' % (len(ref) + 4, ref)
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-git-upload-pack-advertisement')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def test_a_stranger_has_no_login(world, monkeypatch):
    host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), NeedsLogin)
    threading.Thread(target=host.serve_forever, daemon=True).start()
    at, home = 'http://127.0.0.1:%d/' % host.server_port, pathlib.Path(world.env['HOME'])
    for name in ('.netrc', '_netrc'):
        (home / name).write_text('machine 127.0.0.1\nlogin kim\npassword kettle\n', encoding='utf-8')
    for k, v in {**world.env, 'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1'}.items():
        monkeypatch.setenv(k, v)
    assert c.git('ls-remote', '--', at + 'shut', check=False).returncode == 0  # git itself uses it
    assert c.stranger(at + 'open') and not c.stranger(at + 'shut')
    header, mine = 'Authorization: Basic ' + base64.b64encode(b'kim:kettle').decode(), home / '.gitconfig'
    usual = mine.read_text(encoding='utf-8')
    for name in (at, at + 'shut', at.replace('//', '//nobody@') + 'shut'):  # a header that is only for this address
        mine.write_text(usual + '[http "%s"]\n\textraHeader = %s\n' % (name, header), encoding='utf-8')
        assert not c.stranger(at + 'shut') and c.stranger(at + 'open')
    mine.write_text(usual, encoding='utf-8')
    for k, v in {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'http.%s.extraHeader' % at, 'GIT_CONFIG_VALUE_0': header}.items():
        monkeypatch.setenv(k, v)
    assert not c.stranger(at + 'shut') and c.stranger(at + 'open')
    host.shutdown()


def test_another_name_for_a_host_does_not_hide_it(monkeypatch):
    def ssh(args, **_):
        assert args[:2] == ['ssh', '-G'] and args[2] != '-oops'
        return types.SimpleNamespace(stdout=b'user git\nhostname %s\nport 22\n' % {'work': b'GitHub.com'}.get(args[2], args[2].encode()))
    monkeypatch.setattr(c.subprocess, 'run', ssh)
    c.real_host.cache_clear()
    for address in ('git@work:Acme/Shop.git', 'ssh://git@ssh.github.com:443/acme/shop', 'work:acme/shop', 'https://github.com/acme/shop.git'):
        assert c.repository(address) == 'github.com/acme/shop'
    assert c.repository('git@git.example.com:acme/shop') == 'git.example.com/acme/shop'
    assert c.repository('https://work/acme/shop') == 'work/acme/shop' and c.repository('git@-oops:x/y') == '-oops/x/y'
    monkeypatch.setattr(c.subprocess, 'run', lambda *_, **__: open('/no/such/program', encoding='utf-8'))
    c.real_host.cache_clear()
    assert c.repository('git@work:acme/shop') == 'work/acme/shop'
    c.real_host.cache_clear()


def test_a_private_board_cannot_be_on_an_unknown_host_that_shows_it_to_everybody(world, tmp_path):
    """The host is git.example.com, reached with ssh, which is a program of this test.  Over https it shows only the repository `open`."""
    ssh = tmp_path / 'ssh.py'
    ssh.write_text('import os, shlex, subprocess, sys\ndo, path = shlex.split(sys.argv[-1])\nsys.exit(subprocess.run('
                   '["git", do[4:], os.path.join(%r, os.path.basename(path))]).returncode)\n' % str(world.shared), encoding='utf-8')
    known = {'GIT_SSH_COMMAND': '"%s" "%s"' % (pathlib.Path(sys.executable).as_posix(), ssh.as_posix()), 'GIT_SSH_VARIANT': 'ssh',
             'https_proxy': 'http://127.0.0.1:9'}  # no test reaches a real host
    for name in ('open', 'shut'):
        world.git(world.project(name), 'remote', 'set-url', 'origin', 'git@git.example.com:acme/%s.git' % name)
    world.git(world.work, 'config', '--global', 'url.%s.insteadOf' % (world.shared / 'open.git').as_posix(),
              'https://%s@git.example.com/acme/open.git' % 'nobody:none')
    said = world.run(world.work / 'open', 'init', '--only-for', 'git.example.com/*', env=known, code=3)
    assert 'A board for private matters cannot be here' in said
    assert 'not known to be public' in world.run(world.work / 'open', 'init', env=known, code=3)
    world.run(world.work / 'open', 'project', '--public', env=known, code=1)  # it is kept, although there is no board yet
    assert 'Only what everybody may read belongs there' in world.run(world.work / 'open', 'init', env=known)
    assert 'Only these projects may use it' in world.run(world.work / 'shut', 'init', env=known)
    said = world.run(world.work / 'shut', 'claim', 'Paint the door', env=known)
    assert 'Its host does not say whether everybody can read it' in said


# ---- who may use a board
def test_a_change_of_who_may_use_a_board_stops_everybody(three):
    three.run(three.web, 'tell', 'shop', PLAN)
    three.limits('only-for: []\n')
    said = three.run(three.web, 'tell', 'shop', 'More', code=3)
    assert 'was for local/*, lab, and now it is for any project' in said
    notes = str(three.shared / 'notes.git')
    three.run(three.web, '--board', notes, 'tell', 'shop', 'More', code=3)  # to name a board is not to agree to that
    three.run(three.web, '--board', notes, 'init', code=3)
    three.run(three.web, 'agree', notes, 'local/*, lab', code=3)
    three.run(three.web, '--as', 'ann', 'agree', notes, 'any project', code=2)
    three.run(three.web, 'inbox', code=3)
    assert 'is for any project. Your person agreed' in three.run(three.web, 'agree', 'notes', 'any project')
    three.run(three.web, 'inbox')


@pytest.mark.parametrize('kept', [True, False])
def test_an_agreement_that_cannot_be_kept_is_none(kept, capsys):
    here = types.SimpleNamespace(memory={}, remember=lambda **_: kept, public=lambda addresses: dict.fromkeys(addresses, False))
    board = types.SimpleNamespace(here=here, place=('/srv/notes', 'agent-board'), address='/srv/notes', used_by=lambda: 'any project',
                                  read_by_all=lambda: False, openness=lambda: c.SHARED, settings={}, limit=lambda name: 100)
    with contextlib.nullcontext() if kept else pytest.raises(c.Failed, match='Nothing was changed'):
        c.agree(board, types.SimpleNamespace(readers='any project'))
    assert ('Your person agreed' in capsys.readouterr().out) == kept


@pytest.mark.parametrize('command', [('tell', 'shop', PLAN), ('claim', PLAN), ('project', '--about', PLAN)])
def test_a_change_of_who_may_use_a_board_stops_a_text_that_is_on_its_way(three, tmp_path, command):
    here, once = tmp_path / 'person', tmp_path / 'once.py'
    three.git(tmp_path, 'clone', '-q', '-b', 'agent-board', str(three.shared / 'notes.git'), str(here))
    (here / 'board.yaml').write_text((here / 'board.yaml').read_text(encoding='utf-8').replace('"local/*", lab', ''), encoding='utf-8')
    three.git(here, 'commit', '-qam', 'by hand')
    once.write_text('import subprocess\nsubprocess.run(["git", "push", "-q"], cwd=%r)\n' % str(here))  # while the text is being checked
    said = three.run(three.web, *command, env={'COORDINATOR_CHECK': '%s %s' % (sys.executable, once)}, code=3)
    assert 'now it is for any project' in said and 'only-for: []' in three.file('board.yaml')
    assert 'second spout' not in three.git(three.shared / 'notes.git', 'log', '-p', 'agent-board')


def test_no_command_sends_a_text_that_was_not_checked(three, monkeypatch):
    for k, v in three.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(three.web)
    monkeypatch.setattr(c, 'fits', lambda *_, **__: None)  # as if a command had forgotten it
    monkeypatch.setenv('COORDINATOR_CHECK', '%s -c "import sys; sys.exit(\'spout\' in sys.stdin.read())"' % sys.executable)
    before = three.files()
    for command in (('tell', 'shop', PLAN), ('claim', PLAN), ('add', 'Paint', '--goal', PLAN), ('claim', 'Paint', '--note', PLAN),
                    ('project', '--about', PLAN)):
        assert c.main(command) == 3
    assert three.files() == before


def test_a_board_of_somebody_else_cannot_invite_a_private_project(world):
    for name, owner in (('notes', 'lab'), ('shop', 'acme'), ('ours', 'acme')):
        world.git(world.project(name), 'remote', 'set-url', 'origin', 'git@git.example.com:%s/%s.git' % (owner, name))
    ssh = world.shared / 'ssh.py'  # the host of these addresses is this computer
    ssh.write_text('import shlex, subprocess, sys\nwhat, path = shlex.split(sys.argv[-1])\n'
                   'sys.exit(subprocess.call(["git", what[4:], %r + path.rpartition("/")[2]]))\n' % (world.shared.as_posix() + '/'))
    known, shop = {'https_proxy': 'http://127.0.0.1:9', 'GIT_SSH_VARIANT': 'simple', 'GIT_SSH_COMMAND': '"%s" "%s"' % (
        pathlib.Path(sys.executable).as_posix(), ssh.as_posix())}, world.work / 'shop'
    world.run(world.work / 'notes', 'init', '--only-for', 'git.example.com/*', env=known)
    before = world.files()
    world.run(world.work / 'ours', 'init', '--only-for', 'git.example.com/acme/*', env=known)
    assert 'ours.git' in world.run(shop, 'claim', PLAN, env=known)  # one of the same owner needs no word
    said = world.run(shop, '--board', 'notes', 'claim', PLAN, env=known, code=1)
    assert 'belongs to somebody else' in said and 'What they can do: http' in said and world.files() == before
    world.run(shop, '--board', 'git@git.example.com:lab/notes.git', 'init', env=known, code=3)
    world.run(shop, '--board', 'notes', 'inbox', env={**known, 'COORDINATOR_BOARD': 'git@git.example.com:lab/notes.git'})
    world.run(shop, '--board', 'notes', 'inbox', env=known, code=1)  # that was a word for as long as it is set
    world.run(shop, 'agree', 'notes', 'git.example.com/*', env=known)
    world.run(shop, '--board', 'notes', 'tell', 'notes', 'Hello there', env=known)


def test_a_project_that_becomes_private_needs_a_word_for_a_board_that_it_used_before(world, tmp_path, monkeypatch):
    for k in ('HOME', 'USERPROFILE', 'GIT_CONFIG_NOSYSTEM'):
        monkeypatch.setenv(k, world.env[k])
    here, web = c.Here(str(world.project('web'))), 'github.com/me/web'
    monkeypatch.setattr(here, 'public', lambda addresses: dict.fromkeys(addresses, False))
    board = c.Board(('https://github.com/lab/notes', c.BRANCH), str(tmp_path / 'board'), lambda _: c.Me('web', 'x', web, public=True), here)
    board.files = {'board.yaml': 'format: 1\nonly-for: ["%s"]\n' % web}
    board.read()
    assert not c.unmet(board)
    c.trust(board)
    board.me = c.Me('web', 'x', web)
    assert 'your person has not agreed' in c.unmet(board)
    c.agree(board, types.SimpleNamespace(readers=web))
    assert not c.unmet(board)


def test_a_board_with_a_space_in_its_address_is_remembered(world):
    notes = world.project('our notes')
    world.run(notes, 'init', '--only-for', 'local/*')
    world.run(world.project('web'), 'inbox')
    here = world.work.parent / 'by-hand'
    world.git(world.work, 'clone', '-q', '-b', 'agent-board', str(world.shared / 'our notes.git'), str(here))
    (here / 'board.yaml').write_text((here / 'board.yaml').read_text().replace('"local/*"', ''))
    world.git(here, 'commit', '-qam', 'by hand')
    world.git(here, 'push', '-q')
    assert 'was for local/*, and now it is for any project' in world.run(world.work / 'web', 'tell', 'our-notes', 'Hello', code=3)


# ---- another check in between, such as a verifier
def test_another_check_can_stop_a_text(three, tmp_path):
    check = tmp_path / 'check.py'
    check.write_text('import sys\nif "coins" in sys.stdin.read():\n    print("prices are private")\n    sys.exit(1)\n')
    env = {'COORDINATOR_CHECK': '%s %s' % (sys.executable, check)}
    before = three.files()
    assert 'refused it: prices are private' in three.run(three.web, 'tell', 'shop', 'News', '--text', PLAN, env=env, code=3)
    assert 'refused it' in three.run(three.web, '--publish', 'tell', 'shop', 'News', '--text', PLAN, env=env, code=3)
    for wrong in ('no-such-check', ' ', '"no-such-check'):
        assert 'cannot be run' in three.run(three.web, 'tell', 'shop', 'News', env={'COORDINATOR_CHECK': wrong}, code=1)
    assert three.files() == before
    three.run(three.web, 'tell', 'shop', 'News', '--text', 'All is well.', env=env)


# ---- what a host says
@pytest.mark.parametrize('address, answer, expected', [
    ('https://github.com/acme/shop.git', {'private': False}, True), ('git@github.com:acme/shop', {'private': True}, False),
    ('https://github.com/acme/shop', 404, False), ('https://github.com/acme/shop', 403, None), ('https://github.com/acme/shop', {}, None),
    ('https://gitlab.com/acme/tools/shop', {'visibility': 'public'}, True),
    ('https://gitlab.com/acme/shop', {'visibility': 'internal'}, False),
    ('https://bitbucket.org/acme/shop', {'is_private': False}, True), ('https://git.example.com/acme/shop', {'private': False}, None),
    ('/srv/shop', {'private': False}, None)])
def test_only_a_clear_answer_makes_a_repository_public(monkeypatch, address, answer, expected):
    def urlopen(ask, timeout):
        if isinstance(answer, int):
            raise urllib.error.HTTPError(ask.full_url, answer, 'no', None, None)
        assert ask.full_url.startswith('https://') and 'acme' in ask.full_url and 'Authorization' not in ask.headers
        return io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(c.urllib.request, 'urlopen', urlopen)
    assert c.public(c.repository(address)) is expected
    here = c.Here.__new__(c.Here)
    here.own, here.top, here.memory, here.heard = None, None, {}, {}
    assert here.public([address]) == {address: expected}
