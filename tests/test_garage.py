import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'parkeerhulp'))
from garage import classify, garage_examples


class Garages(unittest.TestCase):
    def setUp(self):
        self.trace, self.map = list(garage_examples())[0][1:]

    def test_examples(self):
        self.assertEqual([classify(t,d) for _,t,d in garage_examples()],['garage','straat','vraag'])

    def test_underground(self):
        self.map[1]['tags']['parking'] = 'underground'
        self.assertEqual(classify(self.trace,self.map),'vraag')

    def test_timing_and_accuracy(self):
        for key,value in [('acc',32),('ts',200)]:
            trace = copy.deepcopy(self.trace)
            trace[-1][key] = value
            self.assertEqual(classify(trace,self.map),'vraag')

    def test_door_or_polygon_alone(self):
        self.assertEqual(classify(self.trace,self.map[1:]),'vraag')
        self.assertEqual(classify(self.trace[0:2],self.map[:1]),'vraag')
        self.assertEqual(classify(self.trace,[]),'straat')

    def test_only_final_fix(self):
        self.assertEqual(classify(self.trace[-1:],self.map),'vraag')
