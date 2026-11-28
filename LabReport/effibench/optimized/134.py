# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def canCompleteCircuit(self, gas, cost):
        n=len(gas)
        start=end=n-1
        balance=gas[start]-cost[start]
        visited=1
        while visited<n:
            if balance<0:
                start-=1
                balance+=gas[start]-cost[start]
            else:
                end=(end+1)%n
                balance+=gas[end]-cost[end]
            visited+=1
        return -1 if balance<0 else start
