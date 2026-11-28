# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def maxProfit(self, prices):
        best=0
        minimum=float('inf')
        for price in prices:
            if price<minimum:
                minimum=price
            profit=price-minimum
            if profit>best:
                best=profit
        return best
