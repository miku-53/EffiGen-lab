# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def maxArea(self, height):
        left,right=0,len(height)-1
        best=0
        while left<right:
            a,b=height[left],height[right]
            area=(a if a<b else b)*(right-left)
            if area>best:
                best=area
            if a<b:
                left+=1
            else:
                right-=1
        return best
