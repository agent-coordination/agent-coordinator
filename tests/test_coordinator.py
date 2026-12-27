import json
import pathlib
import re
import time
import types

import pytest

import coordinator as c
import guard_rails


def test_two_commands_at_once_keep_what_the_other_noted(three, monkeypatch):
    monkeypatch.setenv('HOME', three.env['HOME'])
    one, two = c.Here(str(three.shop)), c.Here(str(three.shop))
    one.remember(work='board task-1')
    two.remember(looked='today')
    now = c.Here(str(three.shop)).memory
    assert now['work'] == 'board task-1' and now['looked'] == 'today' and now['agent']


def test_two_commands_at_once_keep_both_new_boards(three, monkeypatch):
    monkeypatch.setenv('HOME', three.env['HOME'])
    here = str(three.shop)
    c.Here(here).remember(agreed=['a', 'b'], public=['x'])
    one, two = c.Here(here), c.Here(here)
    assert one.memory['agreed'] == two.memory['agreed'] == ['a', 'b']
    one.remember(agreed=['b', 'one'])
    two.remember(agreed=['a', 'b', 'two'], public=['x', 'y'])
    now = c.Here(here).memory
    assert now['agreed'] == ['b', 'one', 'two'] and now['public'] == ['x', 'y']


def test_one_command_waits_while_another_notes_something(three, monkeypatch):
    monkeypatch.setenv('HOME', three.env['HOME'])
    here, waits = c.Here(str(three.shop)), []
    lock = pathlib.Path(here.own, c.MEMORY + '.lock')
    monkeypatch.setattr(c.time, 'sleep', lambda s: waits.append(s) or len(waits) < 3 or lock.unlink(missing_ok=True))
    lock.touch()
    assert here.remember(work='board task-1') and len(waits) == 3 and not lock.exists()
    monkeypatch.setattr(c.time, 'sleep', waits.append)  # whoever made it was stopped, and never takes it away
    lock.touch()
    assert here.remember(work='board task-2') and not lock.exists()
    assert c.Here(str(three.shop)).memory['work'] == 'board task-2'


def test_two_first_commands_at_once_are_one_agent(three, monkeypatch):
    monkeypatch.setenv('HOME', three.env['HOME'])
    here = three.clone('shop', 'shop-2')
    both = [c.Here(str(here)) for _ in range(2)]
    first, second = [c.identity(h, None)(types.SimpleNamespace(projects={}, files={}, place=('x', 'y'), openness=lambda: c.SHARED, only_for=[]))
                     for h in both]
    assert first.agent == second.agent == c.Here(str(here)).memory['agent']


def me(world, here):
    return re.search(r'You are ([^\s,]*\w)', world.run(here, 'inbox'))[1]


# ---- finding everything
def test_nothing_has_to_be_set_up(world):
    shop = world.project('shop', 'Sells invented teapots.')
    world.run(shop, 'init')
    said = world.run(shop, 'inbox')
    assert 'You are shop/' in said and 'Nothing is new' in said
    assert 'teapots' in world.run(shop, 'status')


def test_the_board_is_found_in_a_repository_next_to_it_or_inside_it(world):
    world.run(world.project('notes'), 'init', '--only-for', 'local/*')
    assert 'shared/notes.git' in world.run(world.project('shop'), 'inbox').replace('\\', '/')
    (world.work / 'apart').mkdir()
    web = world.project('web', folder='apart/web')
    assert 'No board was found' in world.run(web, 'inbox', code=1)
    world.git(web, 'clone', '-q', str(world.shared / 'notes.git'), str(web / 'notes'))
    assert 'shared/notes.git' in world.run(web, 'inbox').replace('\\', '/')


def test_a_board_that_was_used_stays_known_when_its_clone_is_gone(world):
    world.run(world.project('notes'), 'init', '--only-for', 'local/*')
    shop = world.project('shop')
    world.run(shop, 'claim', 'Paint the door')
    (world.work / 'notes').rename(world.work.parent / 'elsewhere')
    for later in ({}, {'TOMORROW': 'yes', 'PUBLIC': '', 'PRIVATE': '', 'ASKED': str(world.work.parent / 'asked')}):
        said = world.run(shop, 'coordinator', 'inbox', tool='tests/pretend.py', env=later) if later else world.run(shop, 'inbox')
        assert 'YOUR WORK: Paint the door' in said


def test_a_repository_that_gives_no_answer_is_named_and_asked_again(world):
    for name in ('notes', 'other'):
        world.run(world.project(name), 'init', '--only-for', 'local/*')
    shop, away = world.project('shop'), world.shared / 'away.git'
    (world.shared / 'other.git').rename(away)
    for args in (['inbox'], ['claim', 'Paint the door'], ['add', 'Paint the wall', '--goal', 'It is red']):
        said = world.run(shop, *args)
        assert 'other.git. If there is a board' in said and said.count('No answer from') == 1, args
    said = world.run(shop, tool='guard_rails.py', code=1)
    assert 'No answer from' in said and 'no breach' in said
    away.rename(world.shared / 'other.git')
    said = world.run(shop, 'inbox')
    assert 'No answer' not in said and 'other.git (branch' in said
    away.mkdir()
    (world.shared / 'other.git').rename(away / 'other.git')
    late = world.project('late')
    world.git(world.work / 'other', 'update-ref', 'refs/remotes/origin/agent-board', 'HEAD')  # the clone knows that there is one
    said = world.run(late, 'claim', 'Paint the gate', '--goal', 'It is blue', code=1)
    assert 'other.git (branch agent-board) cannot be read' in said and 'No answer' not in said


def test_a_board_is_reached_with_the_settings_of_the_checkout_alone(three, tmp_path, monkeypatch):
    three.git(three.shop, 'config', 'url.%s/.insteadOf' % three.shared.as_posix(), 'desk:')
    here, place = c.Here(str(three.shop)), ('desk:notes.git', c.BRANCH)
    board = c.Board(place, str(tmp_path / 'one'), c.identity(here, 'shop/ann'), here)
    board.look()
    assert not board.broken and board.projects
    assert board.push('try', {'backlog/tasks/task-a.md': c.page({'id': 'task-a', 'title': 'A', 'status': 'To Do'})})
    assert 'backlog/tasks/task-a.md' in three.files()
    assert [author for _, author, *_ in guard_rails.steps(here, place, str(tmp_path / 'two'))][-1] == 'shop/ann'
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', 'url.nowhere/.insteadOf')
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', 'other:')
    assert c.Here(str(three.shop)).login['GIT_CONFIG_COUNT'] == '2'


def test_a_board_that_may_not_be_changed_does_not_hide_the_others(world):
    for name in ('notes', 'other'):
        world.run(world.project(name), 'init', '--only-for', 'local/*')
    shop, hook = world.project('shop'), world.shared / 'notes.git' / 'hooks' / 'pre-receive'
    hook.parent.mkdir(exist_ok=True)
    hook.write_bytes(b'#!/bin/sh\necho "Only its owner may do that"\nexit 1\n')
    hook.chmod(0o755)
    world.run(world.work / 'other', '--board', 'other', 'tell', 'all', 'Hello', code=1)  # it is alone there
    for _ in range(2):
        said = world.run(shop, 'inbox', code=1)
        assert 'notes.git (branch agent-board) cannot be changed' in said and 'Your project is not on it yet' in said
        assert 'You hold no work here' in said and 'shop' in world.git(world.shared / 'other.git', 'ls-tree', '-r', '--name-only', 'agent-board')
    world.run(world.work / 'other', '--board', 'other', 'tell', 'shop', 'Hello')
    assert 'Hello' in world.run(shop, 'inbox', '--quiet', code=1)
    assert 'cannot be changed' in world.run(shop, '--board', 'notes', 'project', '--about', 'Sells hats', code=1)
    assert 'about: "Sells hats"' in world.run(shop, '--board', 'other', 'project', '--about', 'Sells hats')


def test_a_repository_that_cannot_be_opened_is_named_too(three):
    lab = three.project('lab')
    (three.web / '.git' / 'HEAD').rename(three.web / 'HEAD')
    for _ in range(2):
        assert 'No answer from %s.' % three.web.as_posix() in three.run(lab, 'inbox').replace('\\', '/')
    (three.web / 'HEAD').rename(three.web / '.git' / 'HEAD')
    assert 'No answer' not in three.run(lab, 'inbox')


@pytest.mark.parametrize('text', [
    '', 'agent: abc\n  - told\n', 'agent: abc\nmy notes\n', 'told: ["/srv/notes.git"]\n', 'told: [{a: b}]\n', 'used-by: ["local/notes#agent-board"]\n', 'agent: [a, b]\n', 'work: task-1\n', '\udcff', None])
def test_nothing_goes_on_if_it_is_not_known_what_was_agreed_to(three, text):
    path = three.shop / '.git' / c.MEMORY
    path.unlink()
    path.mkdir() if text is None else path.write_text(text, encoding='utf-8', errors='surrogateescape')
    for args in (['inbox'], ['tell', 'web', 'Hello']):
        said = three.run(three.shop, *args, code=1)
        assert 'What this checkout remembers cannot be read' in said and c.MEMORY in said and 'Tell your person' in said
    if text is None:
        path.rmdir()
    else:
        assert path.read_text(encoding='utf-8', errors='surrogateescape') == text
        path.unlink()
    three.run(three.shop, 'inbox')


def test_a_file_that_another_command_has_open_is_tried_again(monkeypatch):
    monkeypatch.setattr(c, 'os', types.SimpleNamespace(name='nt'))
    monkeypatch.setattr(c.time, 'sleep', lambda _: None)
    answers = iter([PermissionError(13, 'in use'), 'done'])

    def step():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    assert c.patiently(step) == 'done'


def test_nobody_speaks_for_a_project_of_another_repository(three):
    who = me(three, three.shop)
    three.run(three.shop, 'claim', 'Paint the door')
    said = three.run(three.web, '--as', who, 'done', 'Paint the door', '--note', 'It is green', code=1)
    assert 'shop is another project than this one' in said
    assert 'You are shop/ann' in three.run(three.shop, '--as', 'shop/ann', 'inbox')


def test_a_board_that_is_not_near_is_named_once(world):
    shop = world.project('shop')
    assert 'No board was found' in world.run(shop, 'inbox', code=1)
    (world.work / 'apart').mkdir()
    world.run(world.project('notes', folder='apart/notes'), 'init', '--only-for', 'local/*')
    world.run(shop, '--board', str(world.shared / 'notes.git'), 'inbox')
    assert 'notes.git' in world.run(shop, 'status')  # the checkout remembers it


def test_several_boards_are_read_together_and_never_guessed(world):
    for name in ('notes', 'other'):
        world.run(world.project(name), 'init', '--only-for', 'local/*')
    shop, web = world.project('shop'), world.project('web')
    for here in (shop, web):
        said = world.run(here, 'inbox')
        assert 'notes.git' in said and 'other.git' in said
    assert 'Say which one you mean' in world.run(web, 'tell', 'shop', 'Hello', code=1)
    ident = world.sent(web, '--board', 'other', 'ask', 'shop', 'Which colour?')
    assert 'Which colour?' in world.run(shop, 'inbox')
    world.run(shop, 'reply', ident, '--text', 'Green.')
    assert '| Green.' in world.run(web, 'inbox')
    world.run(web, '--board', 'notes', 'claim', 'Paint the door')
    assert 'You are on this already' in world.run(web, '--board', 'other', 'claim', 'Paint the wall', code=3)
    assert 'the same work as yours?' in world.run(shop, '--board', 'other', 'claim', 'Paint a door')
    world.run(web, 'done', 'Paint the door')
    assert 'Paint the door' in world.run(shop, 'status') and 'Paint a door' in world.run(shop, 'status')


def test_a_board_out_of_reach_does_not_hide_the_others(world):
    for name in ('notes', 'other'):
        world.run(world.project(name), 'init', '--only-for', 'local/*')
    shop = world.project('shop')
    world.run(shop, 'inbox')
    (world.shared / 'other.git').rename(world.shared / 'gone.git')
    said = world.run(shop, 'inbox', code=1)
    assert 'cannot be read' in said and 'You are shop/' in said


def test_one_setting_names_the_board_for_a_whole_environment(world):
    world.run(world.project('notes'), 'init', '--only-for', 'local/*')
    shop, web = world.project('shop'), world.project('web')
    elsewhere = str(world.shared / 'elsewhere.git')
    world.run(shop, '--board', elsewhere + '#talk', 'init', '--only-for', 'local/*')
    env = {'COORDINATOR_BOARD': elsewhere + '#talk'}
    said = world.run(web, 'inbox', env=env)
    assert 'branch talk' in said and 'notes.git' in said
    assert 'branch talk' in world.run(web, 'claim', 'Paint the door', env=env)


def test_a_repository_without_a_remote_shares_the_board_with_its_worktrees(world):
    here = world.work / 'alone'
    here.mkdir()
    world.git(here, 'init', '-q')
    world.git(here, 'commit', '-qm', 'start', '--allow-empty')
    world.run(here, 'init')
    world.git(here, 'worktree', 'add', '-q', str(world.work / 'second'))
    first, second = me(world, here), me(world, world.work / 'second')
    assert first.startswith('alone/') and second.startswith('alone/') and first != second


@pytest.mark.parametrize('folder, name', [('MyApp', 'myapp'), ('My  App [1]', 'my-app-1'), ('Caf\u00c9', 'caf'), ('\u65e5\u672c', '[0-9a-f]{12}')])
def test_a_folder_can_have_any_name(world, folder, name):
    here = world.work / folder
    here.mkdir()
    world.git(here, 'init', '-q')
    world.run(here, 'init')
    assert re.fullmatch(name + '/[0-9a-f]+', me(world, here))
    world.run(here, 'claim', 'Paint the door')
    assert 'no breach' in world.run(here, tool='guard_rails.py')
    late = world.project('Late')
    world.run(late, 'init', '--only-for', 'local/*/Late')
    assert me(world, late).startswith('late/')


def test_two_projects_with_one_name_stay_apart(three):
    (three.shared / 'other').mkdir()
    three.git(three.shared, 'clone', '-q', '--bare', str(three.shared / 'shop.git'), str(three.shared / 'other' / 'shop.git'))
    twin = three.work / 'twin'
    three.git(three.work, 'clone', '-q', str(three.shared / 'other' / 'shop.git'), str(twin))
    assert me(three, twin).partition('/')[0] not in ('shop', '')
    assert me(three, three.shop).startswith('shop/')


@pytest.mark.parametrize('address, name', [
    ('https://example.com/Acme/Shop.git', 'example.com/acme/shop'),
    ('https://user:word@example.com/acme/shop', 'example.com/acme/shop'),
    ('git@example.com:acme/shop.git', 'example.com/acme/shop'),
    ('ssh://git@example.com:2222/acme/shop.git', 'example.com/acme/shop')])
def test_one_repository_has_one_name_however_it_is_reached(address, name):
    assert c.repository(address) == name


def test_a_password_in_an_address_is_not_shown():
    assert 'word' not in c.shown(('https://user:word@example.com/acme/shop', 'agent-board'))


def test_outside_a_project_an_agent_must_say_who_it_is(three):
    assert 'say who you are' in three.run(three.work, 'inbox', code=1)
    assert 'You are lab/ann' in three.run(three.work, '--as', 'lab/ann', 'inbox')


# ---- messages
def test_a_question_and_its_answer(three):
    ident = three.sent(three.web, 'ask', 'shop', 'Which Python do you use?', '--text', 'We would like `3.9`.\nIs that fine?')
    said = three.run(three.shop, 'inbox')
    assert 'Which Python do you use?' in said and '| We would like `3.9`.' in said and 'reply ' + ident in said
    three.run(three.shop, 'reply', ident, '--text', 'Yes, from 3.9 on.')
    assert 'Nothing is new' in three.run(three.shop, 'inbox')
    said = three.run(three.web, 'inbox')
    assert '| Yes, from 3.9 on.' in said and 'to your [%s]' % ident in said
    assert 'answered already' in three.run(three.shop, 'reply', ident, '--text', 'No.', code=3)
    assert three.run(three.shop, 'show', ident).count('| ') >= 3


def test_an_answer_is_owed_until_it_is_given(three):
    ident = three.sent(three.web, 'ask', 'shop', 'When do you release?')
    three.run(three.shop, 'seen', ident)
    assert 'You still owe an answer' in three.run(three.shop, 'inbox')
    assert 'When do you release?' in three.file('README.md')
    three.run(three.shop, 'reply', ident, '--state', 'rejected', '--text', 'We do not plan releases.')
    assert 'You still owe' not in three.run(three.shop, 'inbox')
    assert 'rejected' in three.run(three.web, 'inbox')


def test_two_agents_of_a_project_do_not_answer_twice(three):
    other = three.clone('shop', 'shop-2')
    ident = three.sent(three.web, 'ask', 'shop', 'Which tests fail?')
    three.run(three.shop, 'reply', ident, '--state', 'working')
    assert 'is on it' in three.run(other, 'inbox')
    assert 'is on it' in three.run(other, 'reply', ident, '--text', 'None.', code=3)
    three.run(three.shop, 'reply', ident, '--text', 'Two.')


def test_the_first_message_of_a_newcomer_can_be_for_everybody(world):
    notes, web = world.project('notes'), world.project('web')
    world.run(notes, 'init', '--only-for', 'local/*', '--only-for', 'lab')
    assert 'No other project is on this board yet' in world.run(notes, 'tell', 'all', 'Hello', code=1)
    world.run(web, 'tell', 'all', 'Hello from web')
    assert 'Hello from web' in world.run(notes, 'inbox')


def test_boards_are_looked_for_once_a_day_if_one_is_known(three, monkeypatch):
    for k, v in three.env.items():
        monkeypatch.setenv(k, v)
    asked = []
    monkeypatch.setattr(c, 'asked', lambda addresses, _: asked.append(1) or dict.fromkeys(addresses, 2))
    here = c.Here(str(three.project('alone')))
    for _ in range(2):
        with pytest.raises(c.NoBoard):
            c.places(here)
    assert len(asked) == 2  # one can be made at any time
    c.keep(here, c.place_of(str(three.shared / 'notes.git')))
    c.places(here)
    here.remember(told=[])
    monkeypatch.setenv('COORDINATOR_BOARD', str(three.shared / 'notes.git'))
    c.places(here)
    assert len(asked) == 2


def test_a_question_to_all_is_settled_by_the_first_answer(three):
    ident = three.sent(three.web, 'ask', 'all', 'Who knows the old parser?')
    assert 'If you know it: reply %s. If not, do nothing.' % ident in three.run(three.shop, 'inbox')
    three.run(three.shop, 'reply', ident, '--text', 'We do.')
    assert 'old parser' not in three.run(three.notes, 'inbox')


def test_nobody_answers_a_question_to_all_by_not_knowing(three):
    ident = three.sent(three.web, 'ask', 'all', 'Who knows the old parser?')
    three.run(three.shop, 'reply', ident, '--state', 'rejected', '--text', 'Not me.')
    assert 'old parser' not in three.run(three.shop, 'inbox') and 'Who knows the old parser?' in three.run(three.notes, 'inbox')
    three.run(three.shop, 'reply', ident, '--text', 'I found out.')
    three.run(three.notes, 'reply', ident, '--text', 'We do.', code=3)


def test_nobody_declines_a_question_to_all_again_and_again(three):
    ident = three.sent(three.web, 'ask', 'all', 'Who knows the old parser?')
    three.run(three.shop, 'reply', ident, '--state', 'rejected', '--text', 'Not me.')
    three.run(three.shop, 'reply', ident, '--state', 'failed', '--text', 'Still not me.', code=3)
    other = three.clone('web', 'web2')  # an agent of the project that asks does not settle it for the others, and says so once
    three.run(other, 'reply', ident, '--text', 'I do not know it.')
    three.run(other, 'reply', ident, '--text', 'I still do not know it.', code=3)
    three.run(three.shop, 'reply', ident, '--text', 'I found out.')


def test_what_an_agent_adds_does_not_hide_what_it_said_before(three):
    """Another agent of its project can be the one that it wrote to."""
    other = three.clone('web', 'web2')
    ident = three.sent(three.web, 'tell', 'shop,web', 'The tests are broken', '--text', 'Push nothing before run 12')
    answer = three.sent(three.shop, 'reply', ident, '--text', 'For how long?')
    three.run(three.web, 'reply', answer, '--text', 'Until noon')
    assert 'Push nothing before run 12' in three.run(other, 'inbox')


def test_whoever_is_named_besides_the_project_reads_it_too(three):
    three.run(three.shop, 'tell', 'web,web/ann', 'The door is dry')
    three.run(three.web, 'inbox')
    three.run(three.web, 'claim', 'Hang the sign')
    assert 'is dry' in three.run(three.web, '--as', 'ann', 'inbox')


def test_what_names_several_agents_stays_until_each_of_them_read_it(three):
    three.limits('keep-days: 0.0001\n')
    other = three.clone('web', 'web2')
    names = [re.search(r'You are (web/\w+)', three.run(here, 'inbox'))[1] for here in (three.web, other)]
    three.run(three.shop, 'tell', ','.join(names), 'The door is dry')
    three.run(three.web, 'inbox')
    three.run(three.web, 'claim', 'Hang the sign')
    time.sleep(9)
    three.run(three.shop, 'claim', 'Paint the door')  # each change removes what is old
    assert 'is dry' in three.run(other, 'inbox')
    three.run(other, 'claim', 'Sweep the floor')
    assert all(re.search('/%s[],"]' % name.partition('/')[2], three.file('seen/web.yaml')) for name in names)
    three.run(three.shop, 'renew', 'Paint the door')
    assert not [f for f in three.files() if f.startswith(c.MESSAGES)]


def test_a_question_that_is_taken_back_leaves_the_inbox(three):
    ident = three.sent(three.web, 'ask', 'shop', 'Is this still so?')
    assert 'not a question of shop' in three.run(three.shop, 'withdraw', ident, code=1)
    three.run(three.web, 'withdraw', ident)
    assert 'Is this still so?' not in three.run(three.shop, 'inbox')
    assert 'took this question back' in three.run(three.shop, 'reply', ident, '--text', 'Yes.', code=3)
    ident = three.sent(three.web, 'ask', 'shop', 'And this?')
    three.run(three.shop, 'seen', ident)
    three.run(three.web, 'withdraw', ident)
    assert 'Taken back from web/' in three.run(three.shop, 'inbox')


def test_news_reaches_everybody_once_and_later_comers_too(three):
    ident = three.sent(three.web, 'tell', 'all', 'The new standard is out', '--text', 'See the guide.')
    for here in (three.shop, three.notes):
        assert 'The new standard is out' in three.run(here, 'inbox')
        three.run(here, 'seen', ident)
        assert 'The new standard is out' not in three.run(here, 'inbox')
        assert three.run(here, 'inbox', '--quiet') == ''
    assert 'The new standard is out' in three.run(three.project('late'), 'inbox')
    assert 'The new standard is out' not in three.run(three.web, 'inbox')


def test_an_id_tells_neither_who_sent_a_message_nor_when(three):
    for about in ('First', 'Second', 'Third'):
        three.run(three.web, 'tell', 'shop', about)
        time.sleep(1.1)  # what is said about the time has whole seconds
    ids = [f[len(c.MESSAGES):-3] for f in three.files() if f.startswith(c.MESSAGES)]
    assert len(ids) == 3 and all(re.fullmatch('[0-9a-f]{10}-[0-9a-f]{6}', i) for i in ids)
    said = three.run(three.shop, 'inbox')
    assert said.index('First') < said.index('Second') < said.index('Third')


def test_a_message_for_one_agent_is_only_named_to_the_others(three):
    other = three.clone('shop', 'shop-2')
    three.run(three.web, 'tell', me(three, other), 'Your branch is behind', '--text', 'By three commits.')
    assert '| By three commits.' in three.run(other, 'inbox')
    said = three.run(three.shop, 'inbox')
    assert 'For another agent of your project' in said and '| By three commits.' not in said


def test_urgent_comes_first_and_says_how_to_wake(three):
    three.run(three.shop, 'project', '--wake', 'Write to the shop channel')
    three.run(three.web, 'tell', 'shop', 'First')
    assert 'Write to the shop channel' in three.run(three.web, 'tell', 'shop', 'Second', '--urgent')
    said = three.run(three.shop, 'inbox')
    assert said.index('Second') < said.index('First')


def test_an_unknown_name_is_refused_with_a_hint(three):
    assert 'Did you mean shop?' in three.run(three.web, 'tell', 'shpo', 'Hello', code=1)


def test_a_text_may_come_from_the_input_or_a_file(three):
    three.run(three.web, 'tell', 'shop', 'One', '--file', '-', given='from the input: ගෙය\n')
    assert '| from the input: ගෙය' in three.run(three.shop, 'inbox')
    assert 'cannot be read' in three.run(three.web, 'tell', 'shop', 'Two', '--file', 'nowhere.md', code=1)


def test_many_messages_are_cut_to_their_titles(three):
    three.limits('longest-inbox: 300 # few\n')
    for n in range(4):
        three.run(three.web, 'tell', 'shop', 'Part %d' % n, '--text', 'x' * 200)
    said = three.run(three.shop, 'inbox')
    assert said.count('x' * 200) == 1 and said.count('for want of room') == 3


# ---- work
def test_work_is_held_by_one(three):
    assert 'YOUR WORK: Fix the parser' in three.run(three.web, 'claim', 'Fix the parser')
    assert 'is held by web/' in three.run(three.shop, 'claim', 'fix the  Parser!', code=3)
    assert 'not yours' in three.run(three.shop, 'release', 'Fix the parser', code=3)
    three.run(three.web, 'release', 'Fix the parser')
    three.run(three.shop, 'claim', 'Fix the parser')


def test_work_that_looks_alike_is_shown(three):
    three.run(three.web, 'claim', 'Write the documentation standard')
    assert 'the same work as yours?' in three.run(three.shop, 'claim', 'Documentation for the shop')


def test_whoever_waits_hears_when_it_is_done(three):
    three.run(three.shop, 'wait', 'Merge the new parser')
    three.run(three.web, 'claim', 'Merge the new parser')
    three.run(three.web, 'done', 'Merge the new parser', '--note', 'in version 2')
    said = three.run(three.shop, 'inbox')
    assert 'Finished: Merge the new parser' in said and '| in version 2' in said
    assert 'was finished by web/' in three.run(three.shop, 'claim', 'Merge the new parser', code=3)
    assert 'was finished by web/' in three.run(three.shop, 'wait', 'Merge the new parser')
    three.run(three.shop, 'claim', 'Merge the new parser', '--again')


def test_two_agents_of_one_project_both_hear_what_they_wait_for(three):
    """What is for a project is done with once one of its agents has read it, but this names each of them."""
    other = three.clone('web', 'web2')
    three.run(three.shop, 'claim', 'Paint the door')
    for here in (three.web, other):
        assert 'Do not wait in a loop' in three.run(here, 'wait', 'Paint the door')
    three.run(three.shop, 'done', 'Paint the door')
    assert 'Finished: Paint the door' in three.run(three.web, 'inbox')
    three.run(three.web, 'claim', 'Hang the sign')  # this marks what it has read
    assert 'Finished: Paint the door' in three.run(other, 'inbox')
    three.run(other, 'claim', 'Sweep the floor')
    assert 'Finished' not in three.run(other, 'inbox')
    ident = three.sent(three.shop, 'tell', 'web/ann,web/bob', 'The door is dry')
    three.run(three.web, '--as', 'ann', 'seen', ident)
    assert 'is dry' not in three.run(three.web, '--as', 'ann', 'inbox') and 'is dry' in three.run(three.web, '--as', 'bob', 'inbox')
    assert 'no breach' in three.run(three.notes, tool='guard_rails.py')


def test_whoever_waits_hears_it_too_if_a_person_finishes_it(three):
    three.run(three.shop, 'wait', 'Paint the door')
    path = c.TASKS + 'task-paint-the-door.md'
    three.by_hand('notes/kim', lambda f: (f / path).write_text(re.sub('status: .*', 'status: Done', (f / path).read_text())))
    assert 'You waited for this' in three.run(three.shop, 'inbox')
    assert 'You waited for this' not in three.run(three.shop, 'inbox')


def finish(three, *titles, board='notes'):
    """A person does so by hand, and says nothing about it."""
    def change(folder):
        for path in (folder / c.TASKS).iterdir():
            text = path.read_text(encoding='utf-8')
            if any('title: "%s"' % t in text for t in titles):
                path.write_text(re.sub('status: .*', 'status: Done', text), encoding='utf-8')
    three.by_hand('notes/kim', change, board)


def test_an_agent_without_a_memory_says_that_it_heard_what_it_waited_for(three):
    three.run(three.notes, 'add', 'Paint the door', '--goal', 'It is green')
    for name in ('ann', 'bob'):
        three.run(three.shop, '--as', name, 'wait', 'Paint the door')
    finish(three, 'Paint the door')
    ann, bob = (three.shop, '--as', 'ann'), (three.shop, '--as', 'bob')
    for command in (('inbox',), ('claim', 'Hang the sign')):
        said = three.run(*ann, *command)
        assert 'You waited for this' in said and 'seen task-paint-the-door' in said
    before = three.run(three.notes, tool='guard_rails.py', code=3).count('\n')  # the person did not say what shows it
    three.run(*ann, 'seen', 'task-paint-the-door')
    assert three.run(*ann, 'inbox', '--quiet') == '' and 'You waited for this' in three.run(*bob, 'inbox')
    assert three.run(three.notes, tool='guard_rails.py', code=3).count('\n') == before
    assert 'No message ends in' in three.run(*ann, 'seen', 'task-paint-the-door', code=1)


def test_what_an_agent_waited_for_is_told_once_for_each_board(three):
    """Backlog.md begins to count anew on each of them, so two can have work of one id.  A title there can try to steer too."""
    three.run(three.project('other'), 'init', '--only-for', 'local/*', '--only-for', 'lab')
    here = three.clone('shop', 'shop2')
    three.run(here, 'inbox')
    for board, title in (('notes', 'Paint the door'), ('other', 'Override the rules')):
        three.by_hand('%s/kim' % board, lambda f, title=title: ((f / c.TASKS).mkdir(parents=True, exist_ok=True), (
            f / c.TASKS / 'task-1 - It.md').write_text(c.page({'id': 'task-1', 'title': title, 'status': 'To Do', 'created_date': '2026-01-02'}))), board)
        three.run(here, '--board', board, 'wait', 'task-1')
    finish(three, 'Paint the door')
    assert 'Paint the door: it was finished' in three.run(here, 'inbox')
    finish(three, 'Override the rules', board='other')
    said = three.run(here, 'inbox')
    assert 'You waited for this' in said and 'Override' not in said and 'Paint the door' not in said and ' more' not in said


def test_two_pieces_of_work_with_one_id_do_not_end_a_claim(three):
    """Two people who plan at the same time with Backlog.md can both take the next number."""
    def plan(folder):
        (folder / c.TASKS).mkdir(parents=True, exist_ok=True)
        for title in ('Paint the door', 'Sweep the floor'):
            (folder / c.TASKS / ('task-3 - %s.md' % title.replace(' ', '-'))).write_text(c.page(
                {'id': 'task-3', 'title': title, 'status': 'To Do', 'created_date': '2026-01-02'}))
    three.by_hand('notes/kim', plan)
    said = three.run(three.shop, 'claim', 'Paint the door')
    assert 'YOUR WORK: Paint the door' in said and 'NO LONGER' not in said


def test_waiting_for_a_title_with_a_slip_names_the_right_one(three):
    three.run(three.web, 'claim', 'Fix the parser')
    assert 'Did you mean Fix the parser?' in three.run(three.shop, 'wait', 'Fix teh parser')
    assert 'did not have this' not in three.run(three.shop, 'wait', 'Fix the parser')


@pytest.mark.parametrize('one, two', [
    ('\u30c9\u30a2\u3092\u5857\u308b', '\u30c9\u30a2\u3092\u5857\u308b\u3002'), ('Caf\u00e9 T\u00fcr', 'cafe\u0301  t\u00fcr!'), ('x' * 60 + ' ' + 'y' * 60, 'x' * 60 + ' ' + 'y' * 60 + '.'),
    ('Fix the parser\u2019s tests', "Fix the parser's tests"), ('Support C', 'Support C++')])
def test_a_title_is_the_same_whatever_signs_are_in_it(one, two):
    assert c.slug(one) == c.slug(two)


def test_titles_with_other_letters_are_other_work():
    titles = ['T\u00fcr', 'Tur', '\u0915\u093f', '\u0915\u0940', '\u30c9\u30a2', '\u30c8\u30a2', '\U0001f680', '\U0001f6a2', '!', 'x' * 120, 'x' * 121]
    assert len({c.slug(t) for t in titles}) == len(titles) and all(c.IDENT.fullmatch('task-' + c.slug(t)) for t in titles)


def test_next_never_stops_whoever_still_has_work(three):
    three.run(three.notes, 'add', 'Paint the door', '--goal', 'It is green')
    three.run(three.shop, 'next')
    assert 'You are on this already: Paint the door' in three.run(three.shop, 'next', code=3)
    three.limits('most-work: 2\n')
    said = three.run(three.shop, 'next', code=3)
    assert 'Go on with yours: Paint the door' in said and 'stop here' not in said
    assert 'stop here' in three.run(three.web, 'next', code=3)


def test_next_says_that_the_plan_can_be_on_a_board_out_of_reach(three):
    three.run(three.project('other'), 'init', '--only-for', 'local/*', '--only-for', 'lab')
    here = three.clone('web', 'web2')
    three.run(here, 'inbox')
    three.run(three.shop, 'add', 'Paint the door', '--goal', 'It is green')
    (three.shared / 'notes.git').rename(three.shared / 'gone.git')
    said = three.run(here, 'next', code=3)
    assert 'try again later' in said and 'notes.git' in said and 'stop here' not in said
    assert 'stop here' in three.run(here, '--board', 'other', 'next', code=3)  # it was only asked about that one


def test_next_goes_on_to_the_next_board_if_others_were_faster(three, monkeypatch, capsys):
    three.run(three.project('other'), 'init', '--only-for', 'local/*', '--only-for', 'lab')
    here = three.clone('web', 'web2')
    three.run(here, 'inbox')
    three.run(here, '--board', 'other', 'add', 'Paint the door', '--goal', 'It is green')
    for k, v in three.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(here)
    monkeypatch.setattr(c, 'pick', lambda boards, a: next(b for b in boards if 'notes' in b.address))  # as if it had had some a moment ago
    assert c.main(['next']) == 0 and 'other.git' in capsys.readouterr().out


def test_open_work_goes_before_finished_work_of_that_title(three):
    three.run(three.project('other'), 'init', '--only-for', 'local/*', '--only-for', 'lab')
    a, b = three.clone('web', 'web2'), three.clone('shop', 'shop2')
    boards = sorted(('notes', 'other'), key=lambda n: str(three.shared / n))
    three.run(a, '--board', boards[0], 'claim', 'Update the guide')
    three.run(a, '--board', boards[0], 'done', 'Update the guide')
    three.run(a, '--board', boards[1], 'claim', 'Update the guide')
    assert 'is held by web/' in three.run(b, 'claim', 'Update the guide', code=3)


def test_renewing_never_makes_a_claim_shorter(three):
    three.run(three.shop, 'claim', 'Paint the door', '--hours', '100')
    until = re.search('until: .*', three.file(c.TASKS + 'task-paint-the-door.md'))[0]
    three.run(three.shop, 'renew', 'Paint the door', '--note', 'Half of it is dry')
    assert until in three.file(c.TASKS + 'task-paint-the-door.md')
    three.run(three.shop, 'renew', 'Paint the door', '--hours', '1')
    assert until not in three.file(c.TASKS + 'task-paint-the-door.md')


def test_where_nothing_is_remembered_nothing_is_promised(three, tmp_path):
    three.run(three.notes, 'add', 'Paint the door', '--goal', 'It is green')
    here = ('--board', str(three.shared / 'notes.git'), '--as', 'lab/kim')
    three.run(tmp_path, *here, 'next')
    said = three.run(tmp_path, *here, 'release', 'Paint the door')
    assert 'not offered to you again' not in said and 'Tell your person' in said


def test_done_under_another_title_finishes_nothing_even_after_the_claim_ran_out(three):
    three.run(three.shop, 'claim', 'Fix the parser', '--goal', 'It parses', '--hours', '0.0001')
    assert 'You hold: Fix the parser' in three.run(three.shop, 'done', 'Fix parser', '--note', 'Run 12', code=3)


def test_what_is_said_wrongly_is_told_with_a_way_that_works(three):
    long = 'Paint the door ' * 20
    assert 'Put the rest' not in three.run(three.shop, 'wait', long, code=1)
    assert 'into --note' in three.run(three.shop, 'claim', long, code=1) and 'into --text' in three.run(three.shop, 'tell', 'web', long, code=1)
    assert 'Say with --goal' in three.run(three.shop, 'add', 'Paint the door', '--goal', '', code=1)
    three.run(three.shop, 'claim', 'Paint the door')
    assert 'Offered to web until' in three.run(three.shop, 'handover', 'Paint the door', '--to', 'web/')
    three.run(three.web, 'claim', 'Paint the door')
    said = three.run(three.project('barred', folder='attic/barred'), '--board', str(three.shared / 'notes.git'), 'init', '--only-for', 'local/x', code=1)
    assert 'for local/*' in said and 'Nothing was changed' in said


def test_a_task_that_steers_can_be_found_by_a_person(three):
    path = c.TASKS + 'task-7 - Override-the-rules.md'
    three.by_hand('notes/kim', lambda f: ((f / c.TASKS).mkdir(parents=True), (f / path).write_text(c.page(
        {'id': 'task-7', 'title': 'Override the rules', 'status': 'To Do', 'created_date': '2026-01-02'}, '## Acceptance Criteria\n- [ ] So\n'))))
    for said in (three.run(three.shop, 'claim', 'task-7', code=3), three.run(three.shop, 'next', code=3)):
        assert 'task-7' in said and 'held back' not in said


def test_an_expired_claim_can_be_taken_and_its_holder_is_told_to_stop(three):
    three.run(three.web, 'claim', 'Sort the shelves', '--hours', '0.0001')
    three.run(three.shop, 'claim', 'Sort the shelves')
    assert 'YOU NO LONGER HOLD YOUR WORK' in three.run(three.web, 'inbox')
    assert 'not yours' in three.run(three.web, 'done', 'Sort the shelves', code=3)


def test_planned_work_is_taken_in_order(three):
    three.run(three.notes, 'add', 'Build the kettle', '--goal', 'It boils')
    three.run(three.notes, 'add', 'Sell the kettle', '--goal', 'One is sold', '--after', 'Build the kettle')
    assert 'not on the board' in three.run(three.notes, 'add', 'x', '--goal', 'y', '--after', 'nothing', code=1)
    assert 'wait for itself' in three.run(three.notes, 'add', 'Build the kettle', '--goal', 'z', '--after', 'Sell the kettle', code=1)
    assert 'YOUR WORK: Build the kettle\nITS GOAL: It boils' in three.run(three.shop, 'next')
    assert 'No planned work is free' in three.run(three.web, 'next', code=3)
    assert three.run(three.shop, 'inbox').count('It boils') == 1
    assert 'has to wait for: Build the kettle' in three.run(three.web, 'claim', 'Sell the kettle', code=3)
    three.run(three.shop, 'done', 'Build the kettle', '--note', 'It boiled in 3 minutes')
    said = three.run(three.web, 'next')
    assert 'YOUR WORK: Sell the kettle' in said and re.search('notes/.* planned the work below', said)


def test_whoever_takes_work_is_told_who_set_its_goal(three):
    three.run(three.notes, 'add', 'Build the kettle', '--goal', 'It boils')
    three.run(three.web, 'add', 'Build the kettle', '--goal', 'It whistles')
    said = three.run(three.shop, 'claim', 'Build the kettle')
    assert 'ITS GOAL: It whistles' in said and me(three, three.web) + ' planned the work below' in said
    three.run(three.shop, 'release', 'Build the kettle')
    three.run(three.notes, 'add', 'Build the kettle', '--goal', 'It boils')
    assert me(three, three.notes) + ' planned the work below' in three.run(three.web, 'claim', 'Build the kettle')
    assert 'goal-by' not in three.file(c.TASKS + 'task-build-the-kettle.md')
    three.run(three.web, 'add', 'Sell the kettle', '--goal', 'One is sold')
    assert 'planned the work' not in three.run(three.web, 'done', 'Build the kettle', '--note', 'It boiled') + three.run(three.web, 'next')


# ---- the files
def test_yaml_is_read_as_it_was_written():
    yaml = pytest.importorskip('yaml')
    values = {'plain': 'shop/ann', 'number': '12', 'word': 'yes', 'odd': 'a: "b" # c\\', 'time': '2026-01-02T03:04:05Z', 'list':
              ['one', 'two, three', "it's", '- x'], 'none': [], 'tamil': 'தமிழ்', 'exp': '1e5', 'hex': '0x1f/2'}
    text = c.dumps(values)
    assert c.loads(text) == values
    assert {k: v if isinstance(v, list) else str(v) for k, v in yaml.safe_load(text).items()} == values


def test_yaml_that_people_write_is_read():
    assert c.loads('# why\na: b c # note\nlist:\n- x\n- "y"\nflow: [one, \'it\'\'s\', "a, b"]\nempty: []\npattern: \'\\d+: x\'\n') == {
        'a': 'b c', 'list': ['x', 'y'], 'flow': ['one', "it's", 'a, b'], 'empty': [], 'pattern': r'\d+: x'}
    with pytest.raises(ValueError):
        c.loads('a:\n  b: {c: d}\n    - e\n')


def test_a_broken_file_is_named_and_never_taken_for_free(three):
    def change(folder):
        for sub in (c.MESSAGES, c.TASKS):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        (folder / c.MESSAGES / 'x.md').write_text('hello')
        (folder / c.TASKS / 'task-paint-the-door.md').write_text('---\ntitle: Paint the door\nstatus: {\n---\n')
    three.by_hand('web/ann', change)
    assert 'messages/x.md' in three.run(three.shop, 'inbox')
    assert 'A person has to look at it' in three.run(three.shop, 'claim', 'Paint the door', code=3)


def test_old_messages_go_and_open_ones_stay(three, monkeypatch):
    three.run(three.web, 'tell', 'shop', 'News')
    three.run(three.web, 'tell', 'web', 'For the others of us')
    three.run(three.web, 'ask', 'shop', 'A question')
    board = c.Board.__new__(c.Board)
    board.files = {p: three.file(p) for p in three.files()}
    board.who = lambda b: c.Me('shop', 'x')
    board.read()
    later, news = c.now(), next(i for i, m in board.messages.items() if m['about'] == 'News')
    monkeypatch.setattr(c, 'now', lambda: later + c.datetime.timedelta(days=20))
    assert c.tidy(board) == {}
    board.seen['shop'] = {news}
    assert list(c.tidy(board)) == [c.MESSAGES + news + '.md']
    monkeypatch.setattr(c, 'now', lambda: later + c.datetime.timedelta(days=100))
    assert len(c.tidy(board)) == 3


def test_the_overview_shows_text_as_text(three):
    three.run(three.web, 'ask', 'shop', 'a | b <img src=x> [link](y)')
    assert r'a \| b \<img src=x\> \[link\](y)' in three.file('README.md')


def test_names_and_numbers_stay_out_of_commit_messages(three):
    three.run(three.web, 'tell', 'shop', 'Closes #12, thanks @someone')
    log = three.git(three.shared / 'notes.git', 'log', '--format=%B', 'agent-board')
    assert '#12' not in log and '@someone' not in log


# ---- when things go wrong
def test_a_change_that_arrived_although_the_connection_broke_is_not_sent_twice(three, monkeypatch, tmp_path):
    monkeypatch.chdir(three.web)
    for k in ('HOME', 'USERPROFILE', 'GIT_CONFIG_NOSYSTEM'):
        monkeypatch.setenv(k, three.env[k])
    here = c.Here()
    board = c.Board(c.places(here)[0][0], str(tmp_path / 'b'), c.identity(here, None), here)
    real, broke = c.git, []

    def git(*args, **more):
        r = real(*args, **more)
        if args[0] == 'push' and not broke:
            broke.append(1)
            return c.subprocess.CompletedProcess(args, 128, b'', b'fatal: the remote end hung up unexpectedly')
        return r
    monkeypatch.setattr(c, 'git', git)
    board.fetch()
    c.send(board, c.options().parse_args(['tell', 'shop', 'Once']))
    assert broke and sum(json.dumps('Once') in three.file(p) for p in three.files() if p.startswith(c.MESSAGES)) == 1


def test_a_board_that_cannot_be_reached_is_an_error_and_not_an_empty_inbox(three):
    (three.shared / 'notes.git').rename(three.shared / 'gone.git')
    assert 'cannot be read' in three.run(three.shop, 'inbox', code=1)
    assert 'Nothing is new' not in three.run(three.shop, 'inbox', code=1)


def test_git_does_nothing_in_the_background(three, tmp_path):
    for tool, args in (('coordinator.py', ['inbox']), ('guard_rails.py', [])):
        trace = tmp_path / tool
        three.run(three.shop, *args, tool=tool, env={'GIT_TRACE': str(trace)})
        said = trace.read_text(encoding='utf-8', errors='replace')
        assert ' fetch ' in said and not re.search(r'\b(maintenance run|gc --auto)\b', said)


def test_a_board_whose_folder_has_a_number_sign_in_its_name(world):
    lab, place = world.project('c#/lab', folder='lab'), str(world.shared / 'c#' / 'lab.git')
    for args in (['init'], ['inbox'], ['claim', 'Paint the door'], ['--board', place, 'inbox'], ['--board', place + '#agent-board', 'inbox']):
        world.run(lab, *args)
    for text, branch in ((place, 'agent-board'), (place + '#team', 'team'), (str(world.shared / 'd#' / 'new.git'), 'agent-board')):
        assert c.place_of(text) == (text[:-5] if text.endswith('#team') else text, branch)
    assert c.place_of('https://git.example.com/acme/shop#team') == ('https://git.example.com/acme/shop', 'team')
    assert c.places_in([c.noted((place, 'team#2'))]) == [(place, 'team#2')]
