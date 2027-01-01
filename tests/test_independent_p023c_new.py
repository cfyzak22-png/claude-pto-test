"""Additional P0.2.3c independent tests for basis *semantic* relevance.
Run: cd tests && python -B -m unittest -v test_independent_p023c_new
"""
import unittest
import test_p02_3_matrix as T
from pto_core import matrix as MX

class R04_SemanticBasisChecks(T.Base):
    def high_B3(self):
        attrs=[{'target':'W-ТР','attr':k,'value':v,'source_kind':'РД','source_ref':'РД-ЭС'} for k,v in [('скрываемость','да'),('контроль_после_закрытия','невозможен')]]
        r=self.ready(extra=attrs)['АОСР|W-ТР']
        self.assertEqual((r['requirement'],r['confidence'],r['basis']['B']),('требуется','высокая',3))
        self.tx(MX.set_presence,{'row':'АОСР|W-ТР','status':'подтверждено_отсутствие','ref':'ПИСЬМО-7','reason':'Не оформлялся'})
    def test_same_norm_clause_is_not_an_exemption(self):
        self.high_B3()
        # This clause is the ORIGINAL composition clause which the profile relies on to require an AOSR.
        self.tx(MX.decide_row, {'row':'АОСР|W-ТР','decision':'не_требуется',
            'basis_type':'сам_документ', 'basis_ref':'344/пр состав п. 3 (вне логики исключения)',
            'basis_clause':'344/пр|состав|3','reason':'Ссылка на пункт состава, не содержащий исключения'})
        r=self.m()['АОСР|W-ТР']
        verdict,reason=MX.verify_absent(self.s, {'field':'АОСР|W-ТР'})
        self.assertNotEqual((r['requirement'],verdict), ('не_требуется','УСТРАНЕНО'),
            'Ровно тот же пункт, обосновывающий обязательность, принят за исключение из неё')
    def test_unchecked_document_reference_does_not_prove_exception(self):
        self.high_B3()
        # Other legal source may be referenced in the inventory, but it does not establish the asserted exception.
        self.tx(MX.decide_row, {'row':'АОСР|W-ТР','decision':'не_требуется',
             'basis_type':'проект', 'basis_ref':'В РД дано исключение АОСР (ничем не подтверждено)',
             'basis_doc':'РД-ЭС','reason':'Не выполнять АОСР'})
        r=self.m()['АОСР|W-ТР']
        self.assertNotEqual(r['requirement'], 'не_требуется',
            'Documented B3 requirement must not be replaced by unverified RD exception')
    def test_positive_confirmed_AOSR_preserves_resolution(self):
        self.high_B3()
        self.tx(MX.set_presence, {'row':'АОСР|W-ТР','status':'предоставлен','lineage_key':'АОСР-1','link_basis':'инженер'})
        self.assertEqual(MX.verify_absent(self.s,{'field':'АОСР|W-ТР'})[0],'УСТРАНЕНО')
