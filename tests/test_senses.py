from tilecanary.branch_deployments.contracts import Edition, alias_entries
from tilecanary.swatch_vocabulary.rewrite import EXPANSION_BUDGET
from tilecanary.swatch_vocabulary.service import prepare
from tilecanary.primitives import Problem, RequestFrame
from tests import Workspace


def feed_row(key, group, store, finish, build, label, body, tags, counter_only=False):
    return {
        'audience': ['reader', 'reviewer'],
        'body': body,
        'closes': 1796205600,
        'fields': {'build': build, 'cohort': 'stable', 'counter_only': counter_only,
                   'finish': finish, 'quality_floor': 0.5, 'sample_min': 1, 'store': store},
        'group': group,
        'key': key,
        'label': label,
        'market': 'showroom',
        'opens': 1796173200,
        'revision': 1,
        'tags': tags,
    }


class TestSenses(Workspace):
    def terms(self, raw, aliases, **extra):
        frame = RequestFrame.read({'request': 'sense-q', 'query': raw, 'at': self.at, **extra}, self.reader)
        return prepare(frame, Edition(number=3, stamp='senses', aliases=alias_entries(aliases)))

    def install_scene_catalog(self, rows, aliases):
        self.desk.stage({'batch': 'sense-feed', 'rows': rows})
        return self.desk.release({'batch': 'sense-feed', 'expected': 0, 'aliases': aliases, 'at': self.at})

    def test_scene_scoped_sense_follows_finish(self):
        # 同一俗称「硬片」随饰面指向哑光地砖或亮面墙砖。
        aliases = [
            {'term': '硬片', 'target': '哑光 地砖', 'priority': 5, 'when': {'finish': 'matte'}},
            {'term': '硬片', 'target': '亮面 墙砖', 'priority': 5, 'when': {'finish': 'glossy'}},
        ]
        matte = self.terms('找 硬片', aliases, facts={'finish': 'matte'})
        glossy = self.terms('找 硬片', aliases, facts={'finish': 'glossy'})
        other = self.terms('找 硬片', aliases, facts={'finish': 'satin'})
        self.assertEqual(matte.positive, ('哑光', '地砖'))
        self.assertEqual(glossy.positive, ('亮面', '墙砖'))
        self.assertEqual(other.positive, ('硬片',))
        self.assertEqual(other.rewrites, ())

    def test_scoped_and_unconditional_senses_combine_within_budget(self):
        # 场景词义与通用词义在预算内同时生效，而不是只押一个词义。
        aliases = [
            {'term': '硬片', 'target': '柜台 样品', 'when': {'branch': 'north', 'mode': 'counter'}},
            {'term': '硬片', 'target': '库房 备货'},
        ]
        counter = self.terms('硬片', aliases, facts={'branch': 'north', 'mode': 'counter'})
        floor = self.terms('硬片', aliases, facts={'branch': 'north', 'mode': 'floor'})
        self.assertEqual(counter.positive, ('柜台', '样品', '库房', '备货'))
        self.assertEqual(floor.positive, ('库房', '备货'))

    def test_expansion_budget_truncates_and_keeps_explicit_code(self):
        # 扩词超出候选预算时按场景命中、优先级截断，明确输入的工艺代号保留。
        aliases = [
            {'term': '大板', 'target': '哑光 地砖 防滑', 'priority': 5, 'when': {'finish': 'matte'}},
            {'term': '大板', 'target': '岩板 连纹 系列', 'priority': 9},
            {'term': '大板', 'target': '特价 尾货 清仓', 'priority': 1},
        ]
        result = self.terms('大板 GY-07', aliases, facts={'finish': 'matte'})
        self.assertIn('gy-07', result.positive)
        self.assertIn('哑光', result.positive)
        self.assertIn('岩板', result.positive)
        self.assertNotIn('特价', result.positive)
        self.assertEqual(len(result.rewrites), 2)
        introduced = sum(len(span.replacement.split()) for span in result.rewrites)
        self.assertLessEqual(introduced, EXPANSION_BUDGET)

    def test_scope_validation(self):
        with self.assertRaisesRegex(Problem, 'UNKNOWN_ALIAS_SCOPE'):
            alias_entries([{'term': 'x', 'target': 'y', 'when': {'color': 'red'}}])
        with self.assertRaisesRegex(Problem, 'EMPTY_ALIAS_SCOPE'):
            alias_entries([{'term': 'x', 'target': 'y', 'when': {}}])
        with self.assertRaisesRegex(Problem, 'ALIAS_SCOPE_OBJECT_REQUIRED'):
            alias_entries([{'term': 'x', 'target': 'y', 'when': 'matte'}])
        parallel = alias_entries([
            {'term': '硬片', 'target': '哑光 地砖', 'priority': 5, 'when': {'finish': 'matte'}},
            {'term': '硬片', 'target': '亮面 墙砖', 'priority': 5, 'when': {'finish': 'glossy'}},
        ])
        self.assertEqual(len(parallel), 2)
        with self.assertRaisesRegex(Problem, 'OVERLAPPING_ALIASES'):
            alias_entries([
                {'term': '硬片', 'target': '哑光 地砖', 'priority': 5, 'when': {'finish': 'matte'}},
                {'term': '硬片', 'target': '防滑 地砖', 'priority': 5, 'when': {'finish': 'matte'}},
            ])

    def test_same_colloquial_name_recalls_the_scene_swatch(self):
        # 俗称指向随饰面变化时，召回对应该场景的样板。
        self.install_scene_catalog([
            feed_row('matte-floor', 'north', 'north', 'matte', 'v3',
                     '哑光地砖陈列', '哑光地砖样板，门店地面陈列。', ['地砖', '哑光']),
            feed_row('glossy-wall', 'north', 'north', 'glossy', 'v4',
                     '亮面墙砖陈列', '亮面墙砖样板，门店墙面陈列。', ['墙砖', '亮面']),
        ], [
            {'term': '硬片', 'target': '哑光 地砖', 'priority': 5, 'when': {'finish': 'matte'}},
            {'term': '硬片', 'target': '亮面 墙砖', 'priority': 5, 'when': {'finish': 'glossy'}},
        ])
        base = {'at': self.at, 'query': '找 硬片', 'limit': 5}
        matte = self.desk.lookup({**base, 'request': 'scene-matte', 'facts': {
            'branch': 'north', 'finish': 'matte', 'mode': 'floor', 'gray_enabled': True}}, self.reader)
        glossy = self.desk.lookup({**base, 'request': 'scene-glossy', 'facts': {
            'branch': 'north', 'finish': 'glossy', 'mode': 'floor', 'gray_enabled': True}}, self.reader)
        self.assertEqual([row['key'] for row in matte['rows']], ['matte-floor'])
        self.assertEqual([row['key'] for row in glossy['rows']], ['glossy-wall'])

    def test_explicit_process_code_recalls_under_truncation(self):
        # 扩词被预算截断时，明确输入的工艺代号仍能召回样板。
        self.install_scene_catalog([
            feed_row('coded-swatch', 'north', 'north', 'matte', 'v5',
                     '哑光地砖编码陈列', '工艺代号 GY-07 的哑光地砖样板，防滑系列。', ['地砖', '哑光']),
        ], [
            {'term': '大板', 'target': '哑光 地砖 防滑', 'priority': 5, 'when': {'finish': 'matte'}},
            {'term': '大板', 'target': '岩板 连纹 系列', 'priority': 9},
            {'term': '大板', 'target': '特价 尾货 清仓', 'priority': 1},
        ])
        result = self.desk.lookup({'at': self.at, 'query': '大板 GY-07', 'request': 'coded-lookup',
                                   'limit': 5, 'facts': {'branch': 'north', 'finish': 'matte',
                                                         'mode': 'floor', 'gray_enabled': True}}, self.reader)
        self.assertNotIn('特价', result['query']['effective'])
        self.assertIn('GY-07', result['query']['effective'])
        self.assertEqual([row['key'] for row in result['rows']], ['coded-swatch'])

    def test_retired_sense_loses_recall_after_dictionary_update(self):
        # 词典更新后旧词义的召回失效，新查询按当前词义给出生效版本。
        self.install_catalog()
        self.install_observations()
        query = {**self.case['normal'], 'request': 'sense-before'}
        first = self.desk.lookup(query, self.reader)
        self.assertTrue(first['rows'])
        self.desk.release({'expected': 1, 'aliases': [{'term': '素面板', 'target': '亮面 墙砖', 'priority': 5}]})
        fresh = self.desk.lookup({**query, 'request': 'sense-after'}, self.reader)
        self.assertEqual(fresh['versions'], dict(terms=2, index=2, policy=2, receipt=2))
        self.assertNotEqual(first['settings_stamp'], fresh['settings_stamp'])
        self.assertIn('亮面', fresh['query']['effective'])
        self.assertNotIn('瓷砖', fresh['query']['effective'])
        self.assertEqual(fresh['rows'], [])
        self.assertEqual(fresh['status'], 'insufficient_evidence')
